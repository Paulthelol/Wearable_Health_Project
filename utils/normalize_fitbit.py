"""Combine Fitbit metric exports into one timestamp-aligned CSV per participant.

Install: pip install pandas
Raw input: datasets/rawData/HUPA####P/fitbit/*.csv
Run from anywhere: python utils/normalize_fitbit.py
Relative paths are resolved from the project root (parent of utils/).
"""
import argparse
import numpy as np
import re
from collections import Counter
from pathlib import Path
from time import perf_counter

import pandas as pd

INPUT_DIR = Path('./datasets/rawData')
OUTPUT_DIR = Path('./datasets/processedData/fitbit')
REPORTS_DIR = Path('./datasets/reports/fitbit')
TIMESTAMP_FORMAT = '%Y-%m-%dT%H:%M:%S'

# Back-alignment windows: only readings at or before each calories timestamp
# are eligible. Set either value to 0 to require an exact timestamp match.
HEART_RATE_ALIGNMENT_TOLERANCE_SECONDS = 30
STEPS_ALIGNMENT_TOLERANCE_SECONDS = 30

ISSUE_COLUMNS = [
    'participant_id', 'source_file', 'source_line', 'field',
    'issue', 'original_value', 'action'
]
REJECTED_COLUMNS = [
    'participant_id', 'source_file', 'source_line', 'reason', 'raw_row'
]

# Only these three Fitbit metrics are included in normalized outputs.
SCHEMAS = {
    'cals': (['dateTime', 'value'], 'dateTime', {'value': 'calories'}),
    'steps': (['dateTime', 'value'], 'dateTime', {'value': 'steps'}),
    'heart': (['Time', 'Heart Rate'], 'Time', {'Heart Rate': 'heart_rate'}),
}

NUMERIC = {'calories', 'steps', 'heart_rate'}
FIELDS = ['calories', 'steps', 'heart_rate']
OUTPUT_COLUMNS = ['participant_id', 'timestamp'] + FIELDS


def resolve_directory(path):
    root = Path(__file__).resolve().parent.parent
    return path.resolve() if path.is_absolute() else (root / path).resolve()


def metric_from_filename(path, participant_id):
    prefix = participant_id + '_'
    if not path.stem.upper().startswith(prefix.upper()):
        return None
    suffix = path.stem[len(prefix):].lower()
    if re.match(r'^sleep(?:_|$)', suffix):
        return 'excluded_sleep'
    for metric in SCHEMAS:
        if re.match(
            r'^' + re.escape(metric) + r'_\d{4}-\d{2}-\d{2}(?=$|[ _.(])',
            suffix
        ):
            return metric
    return None


def issue(issues, participant, path, line, field, kind, value, action):
    issues.append(dict(
        participant_id=participant,
        source_file=path.name,
        source_line=line,
        field=field,
        issue=kind,
        original_value=value,
        action=action
    ))


def detect_metric(path, filename_metric):
    """Identify heart data by headers; cals/steps share a schema and need filename context."""
    header = pd.read_csv(path, dtype=str, nrows=0, encoding='utf-8-sig')
    columns = header.columns.str.strip().tolist()

    if columns == SCHEMAS['heart'][0]:
        return 'heart', columns

    if columns == SCHEMAS['cals'][0]:
        if filename_metric in ('cals', 'steps'):
            return filename_metric, columns
        return None, columns

    return None, columns


def read_metric(path, participant, metric, issues, rejected):
    """Validate a whole file with vectorized timestamp and numeric conversion."""
    expected, time_field, mapping = SCHEMAS[metric]

    frame = pd.read_csv(
        path, dtype=str, keep_default_na=False, encoding='utf-8-sig'
    )
    frame.columns = frame.columns.str.strip()

    if list(frame.columns) != expected:
        raise ValueError(
            f'Unexpected columns: {list(frame.columns)!r}; '
            f'expected {expected!r}'
        )

    date_match = re.search(
        r'_(\d{4}-\d{2}-\d{2})(?=$|[ _.(])', path.stem
    )
    file_date = date_match.group(1) if date_match else None

    raw_time = frame[time_field].str.strip()

    # Parsing the distinct values avoids repeated conversion of recurring time strings.
    unique_times = pd.Series(raw_time.unique(), dtype='str')
    full_times = (
        file_date + 'T' + unique_times if file_date else unique_times
    )
    parsed = pd.to_datetime(
        full_times, errors='coerce', format='mixed'
    )
    timestamp = raw_time.map(dict(zip(unique_times, parsed)))
    timestamp = pd.to_datetime(timestamp, errors='coerce')

    invalid_time = timestamp.isna()

    for position in np.flatnonzero(invalid_time.to_numpy()):
        original = raw_time.iloc[position]
        kind = 'missing_timestamp' if not original else 'invalid_timestamp'
        line = position + 2

        issue(
            issues, participant, path, line, time_field,
            kind, original, 'row rejected'
        )

        rejected.append(dict(
            participant_id=participant,
            source_file=path.name,
            source_line=line,
            reason=kind,
            raw_row=repr(frame.iloc[position].to_dict())
        ))

    valid = ~invalid_time

    data = pd.DataFrame({
        'participant_id': participant,
        'timestamp': timestamp.loc[valid],
        '_source_file': path.name,
        '_source_line': frame.index[valid] + 2,
    }, index=frame.index[valid])

    for source, target in mapping.items():
        raw = frame[source].str.strip()
        missing = raw.eq('')
        converted = pd.to_numeric(raw, errors='coerce')

        invalid = ~missing & (
            converted.isna() | ~np.isfinite(converted)
        )

        for position in np.flatnonzero((valid & missing).to_numpy()):
            issue(
                issues, participant, path, position + 2, source,
                'missing_value', '', 'retained as blank'
            )

        for position in np.flatnonzero((valid & invalid).to_numpy()):
            issue(
                issues, participant, path, position + 2, source,
                'invalid_numeric', raw.iloc[position],
                'cell retained as blank'
            )

        data[target] = converted.where(~invalid).loc[valid]

    return data.reset_index(drop=True), len(frame)


def combine_records(records, issues, participant):
    """Merge duplicate metric timestamps, then align metrics to calories timestamps."""
    if not records:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    frame = pd.concat(records, ignore_index=True).reindex(columns=[
        'participant_id', 'timestamp', *FIELDS,
        '_source_file', '_source_line'
    ])

    # Preserve the existing conflict audit and last-nonblank-wins behavior.
    for field in FIELDS:
        filled = frame.loc[
            frame[field].notna(),
            ['timestamp', field, '_source_file', '_source_line']
        ].copy()

        if filled.empty:
            continue

        previous = filled.groupby('timestamp', sort=False)[field].shift()
        changed = previous.notna() & filled[field].ne(previous)

        for index, row in filled.loc[changed].iterrows():
            issue(
                issues, participant, Path(row['_source_file']),
                row['_source_line'], field,
                'conflicting_same_timestamp',
                f"previous={previous.loc[index]!r}; incoming={row[field]!r}",
                'last nonblank value selected'
            )

    # First collapse duplicate readings of each metric at identical timestamps.
    combined = (
        frame.groupby('timestamp', sort=False)[FIELDS]
        .last()
        .reset_index()
    )
    combined = combined.sort_values('timestamp').reset_index(drop=True)

    # Calories define the output timeline. Without calorie readings there are
    # no anchor timestamps, so there is no normalized output row to emit.
    aligned = combined.loc[
        combined['calories'].notna(),
        ['timestamp', 'calories']
    ].copy()

    if aligned.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    aligned = aligned.sort_values('timestamp').reset_index(drop=True)

    tolerances = {
        'heart_rate': HEART_RATE_ALIGNMENT_TOLERANCE_SECONDS,
        'steps': STEPS_ALIGNMENT_TOLERANCE_SECONDS,
    }

    for field, seconds in tolerances.items():
        if seconds < 0:
            raise ValueError(
                f'{field} alignment tolerance cannot be negative'
            )

        # Drop missing values before merge_asof so a blank reading at an exact
        # timestamp does not hide the most recent earlier valid measurement.
        readings = combined.loc[
            combined[field].notna(),
            ['timestamp', field]
        ].copy()

        readings = (
            readings.sort_values('timestamp')
            .reset_index(drop=True)
        )

        if readings.empty:
            aligned[field] = np.nan
            continue

        matched = pd.merge_asof(
            aligned[['timestamp']],
            readings,
            on='timestamp',
            direction='backward',
            tolerance=pd.Timedelta(seconds=seconds),
            allow_exact_matches=True,
        )

        aligned[field] = matched[field]

    aligned.insert(0, 'participant_id', participant)

    return (
        aligned.reindex(columns=OUTPUT_COLUMNS)
        .reset_index(drop=True)
    )


def process_patient(directory, output_dir, issues, rejected):
    participant = directory.name.upper()
    started = perf_counter()

    records, details = [], []
    accepted_count = 0

    source_dir = directory / 'fitbit'
    paths = sorted(source_dir.glob('*.csv')) if source_dir.is_dir() else []

    print(
        f'\n{participant}: processing {len(paths)} source file(s)',
        flush=True
    )

    for number, path in enumerate(paths, start=1):
        file_started = perf_counter()

        print(
            f'  [{number}/{len(paths)}] {path.name} ...',
            flush=True
        )

        metric = metric_from_filename(path, participant)

        if metric == 'excluded_sleep':
            details.append((
                path.name, 'excluded', 0, 0,
                'sleep data intentionally excluded'
            ))
            print(
                f'      EXCLUDED: sleep data not requested '
                f'({perf_counter() - file_started:.2f}s)',
                flush=True
            )
            continue

        before = len(issues)

        try:
            detected, columns = detect_metric(path, metric)

            if detected is None:
                reason = (
                    f'ambiguous metric: columns {columns!r} do not identify '
                    f'calories versus steps'
                    if columns == SCHEMAS['cals'][0]
                    else f'unrecognized columns: {columns!r}'
                )

                issue(
                    issues, participant, path, '', 'file',
                    'unrecognized_or_ambiguous_schema',
                    reason, 'file skipped'
                )

                details.append((
                    path.name, 'skipped', 0, 0, reason
                ))

                print(
                    f'      SKIPPED: {reason} '
                    f'({perf_counter() - file_started:.2f}s)',
                    flush=True
                )
                continue

            if (
                detected == metric
                and detected in ('cals', 'steps')
                and columns == SCHEMAS['cals'][0]
            ):
                issue(
                    issues, participant, path, '', 'metric',
                    'metric_inferred_from_filename',
                    f'filename={metric}; generic columns={columns!r}',
                    f'accepted as {detected}'
                )

                print(
                    f'      INFERRED: generic columns; '
                    f'filename identifies {detected}',
                    flush=True
                )

            if detected != metric:
                issue(
                    issues, participant, path, '', 'metric',
                    'filename_metric_mismatch',
                    f'filename={metric or "unrecognized"}; '
                    f'detected={detected}; columns={columns!r}',
                    f'recovered as {detected}'
                )

                print(
                    f'      RECOVERED: filename implies '
                    f'{metric or "unknown"}; headers identify {detected}',
                    flush=True
                )

            data, total = read_metric(
                path, participant, detected, issues, rejected
            )

        except (
            OSError, ValueError, pd.errors.ParserError, UnicodeError
        ) as error:
            issue(
                issues, participant, path, '', 'file',
                'file_error', str(error), 'file skipped'
            )

            details.append((
                path.name, 'skipped', 0, 0, str(error)
            ))

            print(
                f'      SKIPPED: {error} '
                f'({perf_counter() - file_started:.2f}s)',
                flush=True
            )
            continue

        records.append(data)
        accepted_count += len(data)

        details.append((
            path.name, detected, total, len(data),
            f'{len(issues) - before} issues'
        ))

        print(
            f'      {len(data):,}/{total:,} accepted; '
            f'{len(issues) - before} issue(s) '
            f'({perf_counter() - file_started:.2f}s)',
            flush=True
        )

    print(
        f'  Combining {accepted_count:,} accepted records ...',
        flush=True
    )

    combined = combine_records(records, issues, participant)

    destination = output_dir / f'{participant}_fitbit_normalized.csv'

    combined.to_csv(
        destination,
        index=False,
        date_format=TIMESTAMP_FORMAT
    )

    return {
        'participant': participant,
        'files': details,
        'records': accepted_count,
        'rows': len(combined),
        'seconds': perf_counter() - started,
        'destination': destination.name
    }


def write_reports(reports_dir, results, issues, rejected):
    pd.DataFrame(
        issues, columns=ISSUE_COLUMNS
    ).to_csv(
        reports_dir / 'quality_issues.csv',
        index=False
    )

    pd.DataFrame(
        rejected, columns=REJECTED_COLUMNS
    ).to_csv(
        reports_dir / 'rejected_rows.csv',
        index=False
    )

    counts = Counter(item['issue'] for item in issues)

    lines = [
        'FITBIT NORMALIZATION REPORT',
        '=' * 72,
        f'Patients processed: {len(results)}',
        f'Source files discovered: '
        f'{sum(len(r["files"]) for r in results)}',
        f'Sleep files intentionally excluded: '
        f'{sum(sum(f[1] == "excluded" for f in r["files"]) for r in results):,}',
        f'Source records accepted: '
        f'{sum(r["records"] for r in results):,}',
        f'Combined output rows: '
        f'{sum(r["rows"] for r in results):,}',
        f'Rejected records: {len(rejected):,}',
        f'Quality issue entries: {len(issues):,}',
        '',
        'ISSUE COUNTS',
        '-' * 72
    ]

    lines.extend(
        f'{name}: {count:,}'
        for name, count in sorted(counts.items())
    )

    if not counts:
        lines.append('None')

    lines.extend([
        '',
        'PER-PATIENT RESULTS',
        '-' * 72
    ])

    for result in results:
        lines.extend([
            '',
            f'{result["participant"]}: {result["destination"]}',
            f'  Accepted source rows: {result["records"]:,}',
            f'  Output calories timestamps: {result["rows"]:,}',
            f'  Processing time: {result["seconds"]:.2f}s'
        ])

        for filename, status, total, accepted, detail in result['files']:
            lines.append(
                f'  {filename}: {status}, '
                f'accepted={accepted:,}/{total:,}; {detail}'
            )

    lines.extend([
        '',
        'NOTES',
        '-' * 72,
        'Calories timestamps define the output timeline; rows without a valid calories value are omitted.',
        f'Heart rate is back-aligned within '
        f'{HEART_RATE_ALIGNMENT_TOLERANCE_SECONDS} seconds.',
        f'Steps are back-aligned within '
        f'{STEPS_ALIGNMENT_TOLERANCE_SECONDS} seconds; exact matches are preferred.',
        'Back-alignment uses only readings at or before the calories timestamp; future readings are never used.',
        'Daily time-only timestamps use the date embedded in the filename.',
        'Only calories, heart rate, and steps are processed; sleep files are intentionally excluded.',
        'Heart-rate headers override misleading filenames; mismatches are audited.',
        'Calories and steps share dateTime/value headers; recognized filenames identify their metric (audited).',
        'Generic dateTime/value files without a reliable calories/steps filename are skipped.',
        'Conflicting values at the same timestamp use the last nonblank value and are audited.',
        'See quality_issues.csv and rejected_rows.csv for row-level details.',
        ''
    ])

    (
        reports_dir / 'normalization_report.txt'
    ).write_text(
        '\n'.join(lines),
        encoding='utf-8'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument('-i', '--input', type=Path, default=INPUT_DIR)
    parser.add_argument('-o', '--output', type=Path, default=OUTPUT_DIR)
    parser.add_argument('--reports', type=Path, default=REPORTS_DIR)

    args = parser.parse_args()

    input_dir, output_dir, reports_dir = map(
        resolve_directory,
        (args.input, args.output, args.reports)
    )

    if len({input_dir, output_dir, reports_dir}) != 3:
        parser.error(
            'Input, output, and report directories must be different'
        )

    if not input_dir.is_dir():
        parser.error(f'Input directory does not exist: {input_dir}')

    patients = sorted(
        path for path in input_dir.iterdir()
        if path.is_dir()
        and re.fullmatch(r'HUPA\d{4}P', path.name, re.I)
        and (path / 'fitbit').is_dir()
    )

    if not patients:
        parser.error(
            f'No HUPA####P/fitbit directories found in {input_dir}'
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    issues, rejected, results = [], [], []

    for directory in patients:
        result = process_patient(
            directory, output_dir, issues, rejected
        )

        results.append(result)

        print(
            f'{result["participant"]}: '
            f'{result["records"]:,} accepted -> '
            f'{result["rows"]:,} timestamps '
            f'({result["seconds"]:.2f}s)',
            flush=True
        )

    write_reports(reports_dir, results, issues, rejected)

    print(
        f'Finished. Reports saved to {reports_dir}'
    )


if __name__ == '__main__':
    main()