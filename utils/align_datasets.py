"""Align normalized Fitbit metrics independently to each participant's CGM timeline."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re

import pandas as pd

# Configuration: relative paths resolve from the repository root (script in utils/).
REPO_ROOT = Path(__file__).resolve().parent.parent
CGM_INPUT_DIR = Path('datasets/processedData/cgm')
FITBIT_INPUT_DIR = Path('datasets/processedData/fitbit')
OUTPUT_DIR = Path('datasets/processedData/alignedData')
REPORT_DIR = Path('datasets/reports/alignedData')
CGM_FILE_GLOB = '*_cgm_normalized.csv'
FITBIT_FILE_GLOB = '*_fitbit_normalized.csv'
TOLERANCE_MINUTES = 5
PRINT_PROGRESS = True
METRICS = ('heart_rate', 'steps', 'calories')
WIDTH = 68


def progress(message):
    if PRINT_PROGRESS:
        print(message, flush=True)


def resolve(path):
    return path if path.is_absolute() else REPO_ROOT / path


def source_files(folder, pattern):
    matches = sorted(folder.rglob(pattern))
    return matches if matches else sorted(folder.rglob('*.csv'))


def participant_from_filename(path):
    match = re.search(r'HUPA\d+P', path.name, re.IGNORECASE)
    return match.group(0).upper() if match else None


def section(title):
    return ['', title, '-' * WIDTH]


def item(label, value):
    return f'  {label:<37} {value}'


def load_sources(paths, kind, issues, totals):
    """Read files once, normalize IDs, parse timestamps, and group by participant."""
    grouped = defaultdict(list)
    for index, path in enumerate(paths, 1):
        progress(f'  [{kind} {index}/{len(paths)}] {path.name}')
        try:
            options = {'low_memory': False, 'dtype': {'participant_id': 'string'}}
            if kind == 'Fitbit':
                needed = {'participant_id', 'timestamp', *METRICS}
                options['usecols'] = lambda col: col in needed
            df = pd.read_csv(path, **options)
        except (OSError, UnicodeError, pd.errors.ParserError, ValueError) as exc:
            issues.append(f'ERROR [{kind}] {path.name}: could not read file ({exc})')
            totals[f'{kind}_unreadable_files'] += 1
            continue

        totals[f'{kind}_source_rows'] += len(df)
        if 'timestamp' not in df:
            issues.append(f'ERROR [{kind}] {path.name}: missing timestamp; {len(df)} rows excluded')
            totals[f'{kind}_missing_timestamp_column'] += len(df)
            continue
        if 'participant_id' not in df:
            inferred = participant_from_filename(path)
            if inferred is None:
                issues.append(f'ERROR [{kind}] {path.name}: cannot infer participant ID; {len(df)} rows excluded')
                totals[f'{kind}_missing_id'] += len(df)
                continue
            df['participant_id'] = inferred
            issues.append(f'WARNING [{kind}] {path.name}: participant ID inferred from filename')

        df['participant_id'] = df['participant_id'].astype('string').str.strip().str.upper()
        bad_id = df['participant_id'].isna() | df['participant_id'].eq('')
        if bad_id.any():
            count = int(bad_id.sum())
            issues.append(f'[{kind}] {path.name}: {count} rows excluded (missing participant ID)')
            totals[f'{kind}_missing_id'] += count
            df = df.loc[~bad_id].copy()

        # Naive timestamps are treated as UTC; both sources must share a timeline.
        df['_time'] = pd.to_datetime(df['timestamp'].astype('string').str.strip(),
                                     errors='coerce', format='ISO8601', utc=True)
        for pid, part in df.groupby('participant_id', sort=True):
            grouped[str(pid)].append(part.copy())
    return grouped


def remove_invalid_times(df, kind, pid, issues, totals):
    invalid = df['_time'].isna()
    count = int(invalid.sum())
    totals[f'{kind}_invalid_time'] += count
    if count:
        issues.append(f'[{pid}] {kind}: {count} rows excluded (invalid/missing timestamp)')
    return df.loc[~invalid].copy()


def align_metric(timeline, fitbit, metric, tolerance):
    """Return backward-aligned values and a compact audit."""
    count = len(timeline)
    audit = Counter()
    warnings = []
    if metric not in fitbit:
        warnings.append(f'{metric}: source column missing')
        return pd.Series(float('nan'), index=range(count)), audit, count, warnings

    values = pd.to_numeric(fitbit[metric], errors='coerce')
    good = values.notna()
    audit['missing_values'] = int(fitbit[metric].isna().sum())
    audit['nonnumeric_values'] = int(fitbit[metric].notna().sum() - good.sum())
    available = pd.DataFrame({'_matched_time': fitbit.loc[good, '_time'], metric: values.loc[good]})
    audit['duplicate_rows'] = int(available['_matched_time'].duplicated().sum())
    if audit['duplicate_rows']:
        audit['conflicting_timestamps'] = int(available.groupby('_matched_time')[metric].nunique().gt(1).sum())
        available = available.drop_duplicates('_matched_time', keep='last')
    available = available.sort_values('_matched_time', kind='stable')
    audit['valid_source_timestamps'] = len(available)
    if available.empty:
        return pd.Series(float('nan'), index=range(count)), audit, count, warnings

    matched = pd.merge_asof(timeline, available, left_on='_time', right_on='_matched_time',
                            direction='backward', tolerance=tolerance)
    unmatched = int(matched[metric].isna().sum())
    offsets = (matched['_time'] - matched['_matched_time']).abs().dt.total_seconds().div(60).dropna()
    audit['unused_source_timestamps'] = len(available) - matched['_matched_time'].dropna().nunique()
    audit['max_offset_minutes'] = float(offsets.max()) if not offsets.empty else None
    return matched[metric], audit, unmatched, warnings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cgm-input', type=Path, default=CGM_INPUT_DIR, help='Normalized CGM directory')
    parser.add_argument('--fitbit-input', type=Path, default=FITBIT_INPUT_DIR, help='Normalized Fitbit directory')
    parser.add_argument('-o', '--output', type=Path, default=OUTPUT_DIR, help='Aligned CSV directory')
    parser.add_argument('--reports', type=Path, default=REPORT_DIR, help='Alignment report directory')
    args = parser.parse_args()

    if TOLERANCE_MINUTES < 0:
        raise ValueError('TOLERANCE_MINUTES must be nonnegative')

    cgm_dir, fitbit_dir = resolve(args.cgm_input), resolve(args.fitbit_input)
    output_dir, report_dir = resolve(args.output), resolve(args.reports)
    output_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / 'alignment_report.txt'
    header = [
        'CGM–FITBIT ALIGNMENT REPORT', '=' * WIDTH,
        item('CGM input', cgm_dir), item('Fitbit input', fitbit_dir),
        item('Aligned output', output_dir), item('Tolerance', f'up to {TOLERANCE_MINUTES} minutes before CGM timestamp'),
        '', 'METHOD', '-' * WIDTH,
        '  CGM timestamps define the output timeline. Fitbit heart rate, steps,',
        '  and calories use the latest timestamp at or before each CGM timestamp,',
        '  within the configured tolerance. One Fitbit value may be reused.',
        '  Missing matches stay blank; CGM rows are not dropped for this reason.',
        '  Naive timestamps are interpreted as UTC. Both normalized sources',
        '  are assumed to share a consistent timeline across participants.',
    ]
    if not cgm_dir.is_dir() or not fitbit_dir.is_dir():
        report_path.write_text('\n'.join(header + ['', 'ERROR: input directory missing.']) + '\n', encoding='utf-8')
        raise SystemExit(f'Input directory missing; see {report_path}')

    totals = Counter()
    source_issues = []
    cgm_files = source_files(cgm_dir, CGM_FILE_GLOB)
    fitbit_files = source_files(fitbit_dir, FITBIT_FILE_GLOB)
    progress(f'Starting CGM–Fitbit alignment (up to {TOLERANCE_MINUTES} minutes before CGM)')
    progress(f'Loading {len(cgm_files)} CGM files...')
    cgms = load_sources(cgm_files, 'CGM', source_issues, totals)
    progress(f'Loading {len(fitbit_files)} Fitbit files...')
    fitbits = load_sources(fitbit_files, 'Fitbit', source_issues, totals)
    progress(f'Found {len(cgms)} CGM and {len(fitbits)} Fitbit participants.')

    participant_reports = []
    tolerance = pd.Timedelta(minutes=TOLERANCE_MINUTES)
    for index, pid in enumerate(sorted(cgms), 1):
        progress(f'[{index}/{len(cgms)}] Aligning {pid}...')
        issues = []
        lines = section(f'PARTICIPANT: {pid}')
        cgm = pd.concat(cgms.pop(pid), ignore_index=True)
        source_count = len(cgm)
        cgm = remove_invalid_times(cgm, 'CGM', pid, issues, totals)
        lines.append(item('CGM source rows', source_count))
        lines.append(item('CGM invalid timestamps excluded', source_count - len(cgm)))
        if cgm.empty:
            lines.append('  No valid CGM timeline; no output written.')
            participant_reports.extend(lines + issues)
            progress('  Skipped: no valid CGM timestamps.')
            continue

        duplicates = int(cgm['_time'].duplicated().sum())
        totals['cgm_duplicate_times_retained'] += duplicates
        if duplicates:
            issues.append(f'CGM: {duplicates} duplicate timestamps retained')
        cgm = cgm.sort_values('_time', kind='stable').reset_index(drop=True)
        aligned = cgm.copy()
        timeline = aligned[['_time']]

        frames = fitbits.pop(pid, None)
        if frames is None:
            issues.append('No Fitbit source data for this participant')
            fitbit = pd.DataFrame(columns=['participant_id', 'timestamp', *METRICS, '_time'])
        else:
            fitbit = pd.concat(frames, ignore_index=True)
        fitbit_count = len(fitbit)
        fitbit = remove_invalid_times(fitbit, 'Fitbit', pid, issues, totals)
        lines.append(item('Fitbit source rows', fitbit_count))
        lines.append(item('Fitbit invalid timestamps excluded', fitbit_count - len(fitbit)))
        lines.append(item('Duplicate CGM timestamps retained', duplicates))
        lines.extend(['', '  METRIC MATCHING', '  ' + '-' * (WIDTH - 2)])

        for metric in METRICS:
            matched_values, audit, unmatched, warnings = align_metric(timeline, fitbit, metric, tolerance)
            aligned[metric] = matched_values.to_numpy()
            matched = len(aligned) - unmatched
            totals[f'{metric}_matched'] += matched
            totals[f'{metric}_unmatched'] += unmatched
            for key in ('missing_values', 'nonnumeric_values', 'duplicate_rows',
                        'conflicting_timestamps', 'unused_source_timestamps'):
                totals[f'{metric}_{key}'] += audit[key]
            lines.extend([
                f'  {metric}',
                item('    Matched CGM rows', f'{matched}/{len(aligned)}'),
                item(f'    Unmatched CGM rows (preceding window)', unmatched),
                item('    Valid Fitbit source timestamps', audit['valid_source_timestamps']),
                item('    Missing / nonnumeric source values',
                     f"{audit['missing_values']} / {audit['nonnumeric_values']}"),
                item('    Duplicate source rows excluded', audit['duplicate_rows']),
                item('    Conflicting duplicate timestamps', audit['conflicting_timestamps']),
                item('    Valid source timestamps unused', audit['unused_source_timestamps']),
                item('    Largest successful time offset',
                     f"{audit['max_offset_minutes']:.2f} min" if audit['max_offset_minutes'] is not None else 'N/A'),
                '',
            ])
            issues.extend(warnings)
            progress(f'  {metric}: matched {matched}/{len(aligned)}; unmatched {unmatched}.')

        aligned['timestamp'] = (pd.to_datetime(aligned['_time'], utc=True).dt.strftime('%Y-%m-%dT%H:%M:%S'))

        destination = output_dir / f'{pid}_cgm_fitbit_aligned.csv'
        aligned.drop(columns=['_time']).to_csv(destination, index=False)
        totals['cgm_output'] += len(aligned)
        lines.append(item('CGM rows written', len(aligned)))
        lines.append(item('Output file', destination.name))
        if issues:
            lines.extend(['', '  QUALITY NOTES', *[f'  - {issue}' for issue in issues]])
        participant_reports.extend(lines)
        progress(f'  Wrote {len(aligned)} rows to {destination.name}.')

    fitbit_only = []
    for pid in sorted(fitbits):
        count = sum(len(frame) for frame in fitbits[pid])
        fitbit_only.append(f'  {pid}: {count} Fitbit rows; no CGM timeline or aligned output')

    summary = section('OVERALL SUMMARY') + [
        item('CGM source rows read', totals['CGM_source_rows']),
        item('CGM rows excluded: missing ID', totals['CGM_missing_id']),
        item('CGM rows excluded: missing time column', totals['CGM_missing_timestamp_column']),
        item('CGM rows excluded: invalid timestamp', totals['CGM_invalid_time']),
        item('CGM rows written', totals['cgm_output']),
        item('CGM duplicate timestamps retained', totals['cgm_duplicate_times_retained']),
        item('Fitbit source rows read', totals['Fitbit_source_rows']),
        item('Fitbit rows excluded: missing ID', totals['Fitbit_missing_id']),
        item('Fitbit rows excluded: missing time column', totals['Fitbit_missing_timestamp_column']),
        item('Fitbit rows excluded: invalid timestamp', totals['Fitbit_invalid_time']),
        item('Unreadable CGM / Fitbit files',
             f"{totals['CGM_unreadable_files']} / {totals['Fitbit_unreadable_files']}"),
        '', '  MATCH RESULTS (one count per CGM row and metric)',
    ]
    for metric in METRICS:
        summary.extend([
            item(f'{metric}: matched / unmatched',
                 f"{totals[f'{metric}_matched']} / {totals[f'{metric}_unmatched']}"),
            item(f'{metric}: unused Fitbit timestamps', totals[f'{metric}_unused_source_timestamps']),
        ])
    summary.extend([
        '', '  Unmatched CGM rows remain in output with blank Fitbit metric values.',
        '  Unused Fitbit timestamps are valid measurements not selected by a match.',
        '  Source-row exclusions and duplicate counts are separate audit categories.',
    ])
    if source_issues:
        summary.extend(section('SOURCE FILE ISSUES') + [f'  - {issue}' for issue in source_issues])
    if fitbit_only:
        summary.extend(section('FITBIT-ONLY PARTICIPANTS') + fitbit_only)
    report = header + summary + section('PARTICIPANT DETAILS') + participant_reports
    report_path.write_text('\n'.join(report) + '\n', encoding='utf-8')
    progress(f"Complete: wrote {totals['cgm_output']} aligned CGM rows. Report: {report_path}")


if __name__ == '__main__':
    main()
