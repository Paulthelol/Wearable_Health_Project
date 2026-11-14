"""Normalize Libre/LibreLink CGM exports into consistent patient-level CSV files.

Raw input: datasets/rawData/HUPA####P/free_style_sensor/*.csv
Run from the project root with: python utils/normalize_cgm.py
Requires pandas. Use --input, --output, and --reports to override directories.

Files are read in sorted filename order. Matching participant/timestamp rows are
collapsed only after all files are loaded, so separate exports for one patient
can contribute to the same output. Scanned glucose has priority over historical
glucose; within either source type, the last nonmissing reading wins. Strip
glucose is retained as its own field. No glucose values are interpolated.
"""

import argparse
import csv
import re
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter
import pandas as pd

# Configuration
# Edit these paths as needed. Relative paths are resolved from the project root
# (the parent of utils/), not from the shell's current working directory.
INPUT_DIR = Path("./datasets/rawData")
OUTPUT_DIR = Path("./datasets/processedData/cgm")
REPORTS_DIR = Path("./datasets/reports/cgm")
OUTPUT_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"

# Legacy export field labels (the carbohydrate header accepts either unit).
EXPECTED_HEADERS = [
    "ID", "Hora", "Tipo de registro", "Histórico glucosa (mg/dL)",
    "Glucosa leída (mg/dL)", "Insulina de acción rápida sin valor numérico",
    "Insulina de acción rápida (unidades)", "Alimentos sin valor numérico",
    "Carbohidratos", "Insulina de acción lenta sin valor numérico",
    "Insulina de acción lenta (unidades)", "Notas", "Glucosa de la tira (mg/dL)",
    "Cetonas (mmol/L)", "Insulina comida (unidades)",
    "Insulina corrección (unidades)", "Insulina cambio usuario (unidades)",
    "Hora anterior", "Hora actualizada",
]

# Consistent output names, in the same order as the original export fields.
COLUMN_NAMES = [
    "record_id", "timestamp", "record_type", "historical_glucose_mg_dl",
    "scanned_glucose_mg_dl", "rapid_insulin_non_numeric", "rapid_insulin_units",
    "food_non_numeric", "carbohydrates_original", "long_insulin_non_numeric",
    "long_insulin_units", "notes", "strip_glucose_mg_dl", "ketones_mmol_l",
    "meal_insulin_units", "correction_insulin_units", "user_changed_insulin_units",
    "previous_timestamp", "updated_timestamp",
]
NUMERIC_COLUMNS = [
    "historical_glucose_mg_dl", "scanned_glucose_mg_dl", "rapid_insulin_units",
    "long_insulin_units", "strip_glucose_mg_dl", "ketones_mmol_l",
    "meal_insulin_units", "correction_insulin_units", "user_changed_insulin_units",
    "carbs_grams_original", "carbs_portions_original",
]
DATE_FORMATS = (
    "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M",
    "%d/%m/%y %H:%M:%S", "%d/%m/%y %H:%M",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
    # LibreLink exports using day-month-year with hyphens
    "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M",
    "%d-%m-%y %H:%M:%S", "%d-%m-%y %H:%M",
)

# The concise schema shared by individual and combined analytical exports.
OUTPUT_COLUMNS = [
    "participant_id", "timestamp", "record_type",
    "glucose", "strip_glucose_mg_dl",
    "rapid_insulin_units", "long_insulin_units",
    "carbohydrates_grams", "carbohydrates_portions",
    "ketones_mmol_l",
    "meal_insulin_units", "correction_insulin_units",
    "user_changed_insulin_units",
]
ISSUE_COLUMNS = [
    "participant_id", "source_file", "source_line",
    "field", "issue", "original_value", "normalized_value",
]
REJECTED_COLUMNS = ["source_file", "source_line", "field_count", "reason", "raw_fields"]


def parse_timestamp(value):
    """Parse one timestamp using supported export formats; return NaT if invalid."""
    value = str(value).strip()
    if not value:
        return pd.NaT
    for date_format in DATE_FORMATS:
        try:
            return pd.Timestamp(datetime.strptime(value, date_format))
        except ValueError:
            continue
    return pd.NaT


def parse_timestamp_column(values):
    """Parse a column efficiently by parsing each distinct timestamp only once."""
    raw = values.astype(str).str.strip()
    unique = pd.Series(raw.unique(), dtype="str")
    parsed = pd.Series(pd.NaT, index=unique.index, dtype="datetime64[ns]")
    for date_format in DATE_FORMATS:
        pending = parsed.isna() & unique.ne("")
        if not pending.any():
            break
        parsed.loc[pending] = pd.to_datetime(
            unique.loc[pending], format=date_format, errors="coerce"
        )
    return raw.map(dict(zip(unique, parsed)))


def filename_date_range(filename):
    """Return filename-encoded start/end dates, or (None, None) if absent."""
    match = re.search(r"(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})", filename)
    if not match:
        return None, None
    return pd.Timestamp(match.group(1)), pd.Timestamp(match.group(2))


# LibreLink exports use a different 19-column layout and separate carb units.
LIBRELINK_HEADERS = [
    "Dispositivo", "Número de serial", "Sello de tiempo del dispositivo",
    "Tipo de registro", "Historial de glucosa mg/dL", "Escaneo de glucosa mg/dL",
    "Insulina de acción rápida no numérica", "Insulina de acción rápida (unidades)",
    "Alimento no numérico", "Carbohidratos (gramos)", "Carbohidratos (porciones)",
    "Insulina de acción larga no numérica", "Insulina de acción larga (unidades)",
    "Notas", "Tira reactiva para glucosa mg/dL", "Cuerpos cetónicos mmol/L",
    "Comida e insulina (unidades)", "Insulina de corrección (unidades)",
    "Insulina del cambio de usuario (unidades)",
]


def find_header(lines):
    """Find a supported Libre/LibreLink header and identify its delimiter/schema."""
    for index, line in enumerate(lines[:50]):
        for delimiter in (";", "\t", ","):
            fields = [value.strip() for value in next(csv.reader([line], delimiter=delimiter))]
            if fields[:5] == EXPECTED_HEADERS[:5]:
                return index, delimiter, fields, "legacy"
            if fields[:6] == LIBRELINK_HEADERS[:6]:
                return index, delimiter, fields, "librelink"
    raise ValueError("No recognized Libre or LibreLink header in first 50 lines")


def read_export(path, participant_id=None):
    """Read one source CSV into the shared internal schema.

    Supports legacy Libre and LibreLink exports, preserves carbohydrate grams
    and portions separately, and returns malformed rows for the audit report.
    It does not yet normalize values or merge duplicate timestamps.
    """
    if participant_id is None:
        match = re.search(r"HUPA\d+P", path.name, flags=re.I)
        participant_id = match.group(0).upper() if match else path.stem
    else:
        participant_id = participant_id.upper()
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as source:
        lines = source.readlines()
    header_index, delimiter, header, schema = find_header(lines)
    if schema == "legacy":
        valid_carbs = ("Carbohidratos (gramos)", "Carbohidratos (raciones)")
        if (len(header) < 18 or header[:8] != EXPECTED_HEADERS[:8]
                or header[8] not in valid_carbs
                or header[9:18] != EXPECTED_HEADERS[9:18]):
            raise ValueError(f"Unexpected legacy header: {header[:19]!r}")
        last = header[18] if len(header) > 18 else ""
        if last not in ("", EXPECTED_HEADERS[18]):
            raise ValueError(f"Unexpected final header: {last!r}")
        expected_count = 19
        carbohydrate_unit = "grams" if header[8].endswith("(gramos)") else "portions"
    else:
        if header[:19] != LIBRELINK_HEADERS:
            raise ValueError(f"Unexpected LibreLink header: {header[:19]!r}")
        expected_count = 19
        carbohydrate_unit = "both"
    if any(value.strip() for value in header[expected_count:]):
        raise ValueError("Unexpected nonempty header fields after core columns")
    accepted, rejected = [], []
    for line_number, row in enumerate(
        csv.reader(lines[header_index + 1:], delimiter=delimiter),
        start=header_index + 2,
    ):
        if not any(value.strip() for value in row):
            continue
        if (len(row) > expected_count and any(value.strip() for value in row[expected_count:])):
            reason = "Unexpected nonempty extra fields"
        elif schema == "librelink" and len(row) < 19:
            reason = "Incomplete LibreLink record"
        elif schema == "legacy" and len(row) < 18:
            reason = "Incomplete legacy record"
        elif schema == "legacy" and len(row) == 18 and last:
            reason = "Missing named final field"
        elif schema == "legacy" and not last and len(row) >= 19 and row[18].strip():
            # Recover genuine records with unexpected clock metadata, not header fragments.
            if not row[0].strip() or pd.isna(parse_timestamp(row[1])):
                reason = "Nonempty unnamed final field without valid record ID/timestamp"
            else:
                reason = None
        else:
            reason = None
        if reason:
            rejected.append({
                "source_file": path.name, "source_line": line_number,
                "field_count": len(row), "reason": reason, "raw_fields": repr(row),
            })
            continue
        row = [value.strip() for value in row[:19]]
        if schema == "legacy":
            row += [""] * (19 - len(row))
            record = dict(zip(COLUMN_NAMES, row))
            record["carbs_grams_original"] = row[8] if carbohydrate_unit == "grams" else ""
            record["carbs_portions_original"] = row[8] if carbohydrate_unit == "portions" else ""
        else:
            # LibreLink has device/serial columns but no record ID or clock-change fields.
            record = dict.fromkeys(COLUMN_NAMES, "")
            mapping = {
                "timestamp": 2, "record_type": 3,
                "historical_glucose_mg_dl": 4, "scanned_glucose_mg_dl": 5,
                "rapid_insulin_non_numeric": 6, "rapid_insulin_units": 7,
                "food_non_numeric": 8, "long_insulin_non_numeric": 11,
                "long_insulin_units": 12, "notes": 13,
                "strip_glucose_mg_dl": 14, "ketones_mmol_l": 15,
                "meal_insulin_units": 16, "correction_insulin_units": 17,
                "user_changed_insulin_units": 18,
            }
            for name, position in mapping.items():
                record[name] = row[position]
            record["carbs_grams_original"] = row[9]
            record["carbs_portions_original"] = row[10]
            record["record_id"] = ""  # Legacy-only field; omitted from analytical exports.
        record.update(
            participant_id=participant_id, source_file=path.name,
            source_line=line_number, carbohydrate_unit=carbohydrate_unit,
            original_timestamp=record["timestamp"],
            unexpected_final_field=(
                row[18] if schema == "legacy" and not last and row[18] else ""
            ),
        )
        accepted.append(record)
    columns = COLUMN_NAMES + [
        "carbs_grams_original", "carbs_portions_original",
        "participant_id", "source_file", "source_line",
        "carbohydrate_unit", "original_timestamp", "unexpected_final_field",
    ]
    return pd.DataFrame(accepted, columns=columns), rejected, delimiter, carbohydrate_unit, participant_id


def normalize_values(frame, filename):
    """Convert timestamps/numeric fields and mark suspicious source values.

    Raw numeric text is retained in helper columns so invalid values can be
    explained in the quality report. Carbohydrate units are never guessed or
    converted between grams and portions.
    """
    for column in ("timestamp", "previous_timestamp", "updated_timestamp"):
        frame[column] = parse_timestamp_column(frame[column])
    frame["invalid_timestamp"] = frame["original_timestamp"].ne("") & frame["timestamp"].isna()
    frame["outside_filename_dates"] = False
    start, end = filename_date_range(filename)
    if start is not None:
        frame["outside_filename_dates"] = frame["timestamp"].notna() & (
            (frame["timestamp"] < start)
            | (frame["timestamp"] >= end + timedelta(days=1))
        )
    for column in NUMERIC_COLUMNS:
        frame[f"{column}_raw"] = frame[column]
        raw = frame[column].astype(str).str.strip()
        values = pd.to_numeric(raw.str.replace(",", ".", regex=False), errors="coerce")
        frame[f"{column}_invalid_numeric"] = raw.ne("") & values.isna()
        frame[column] = values
    # Do not guess a conversion factor between carbohydrate portions and grams.
    frame["carbohydrates_grams"] = frame["carbs_grams_original"]
    frame["carbohydrates_portions"] = frame["carbs_portions_original"]
    return frame


def collect_quality_issues(frame):
    """Build an audit list of invalid timestamps, numbers, and date anomalies."""
    issues = []
    for row in frame.to_dict("records"):
        context = {key: row[key] for key in (
            "participant_id", "source_file", "source_line"
        )}
        def add(field, issue, original, normalized=""):
            issues.append({**context, "field": field, "issue": issue,
                           "original_value": original, "normalized_value": normalized})
        if row["unexpected_final_field"]:
            add("updated_timestamp", "unexpected_final_field",
                row["unexpected_final_field"], row["updated_timestamp"])
        if row["invalid_timestamp"]:
            add("timestamp", "invalid_timestamp", row["original_timestamp"])
        if row["outside_filename_dates"]:
            add("timestamp", "outside_filename_dates", row["original_timestamp"], row["timestamp"])
        for column in NUMERIC_COLUMNS:
            if row[f"{column}_invalid_numeric"]:
                add(column, "invalid_numeric", row[f"{column}_raw"])
    return issues

# Shorter names apply only to analytical exports; internal validation stays unchanged.
EXPORT_RENAMES = {
    "rapid_insulin_units": "rapid_insulin",
    "long_insulin_units": "long_insulin",
    "carbohydrates_grams": "carbs_grams",
    "carbohydrates_portions": "carbs_portions",
    "ketones_mmol_l": "ketones",
    "meal_insulin_units": "meal_insulin",
    "correction_insulin_units": "correction_insulin",
    "user_changed_insulin_units": "user_changed_insulin",
}


def collapse_timestamp_rows(frame):
    """Merge duplicate participant/timestamp rows after every source is loaded.

    Priority rules, in order:
      1. Rows are considered in sorted source-filename order, then source-row order.
      2. For each field other than glucose, keep the last nonmissing value. This
         lets later files update values without erasing earlier nonmissing data.
      3. For glucose, use the last nonmissing scanned reading if any file has
         one; otherwise use the last nonmissing historical glucose reading.
         Thus scanned glucose always outranks historical glucose, even when the
         historical value came from a later file.
      4. Strip glucose is merged by the normal last-nonmissing rule and remains
         a separate column; it never replaces either glucose source.
      5. Rows without a valid timestamp cannot be matched safely, so they are
         retained individually rather than collapsed.

    Returns the collapsed analytical frame and the number of rows removed.
    """
    frame = frame.copy()
    frame["record_type"] = frame["record_type"].replace(r"^\s*$", pd.NA, regex=True)
    import numpy as np
    strip = pd.to_numeric(frame["strip_glucose_mg_dl"], errors="coerce")
    frame["strip_glucose_mg_dl"] = strip.where(np.isfinite(strip) & strip.gt(0))

    # Keep source glucose columns through the merge so scan priority applies across
    # all files, not merely within each individual source row.
    value_fields = [
        column for column in OUTPUT_COLUMNS
        if column not in ("participant_id", "timestamp", "glucose")
    ]
    internal_glucose_fields = [
        "historical_glucose_mg_dl", "scanned_glucose_mg_dl"
    ]
    merge_fields = [*value_fields, *internal_glucose_fields]
    selected = ["participant_id", "timestamp", *merge_fields]
    valid = frame["timestamp"].notna()

    known = frame.loc[valid, selected].copy()
    known[merge_fields] = known.groupby(
        ["participant_id", "timestamp"], sort=False, dropna=False
    )[merge_fields].ffill()
    known = known.drop_duplicates(["participant_id", "timestamp"], keep="last")
    known["glucose"] = known["scanned_glucose_mg_dl"].combine_first(
        known["historical_glucose_mg_dl"]
    )

    unknown = frame.loc[~valid, selected].copy()
    unknown["glucose"] = unknown["scanned_glucose_mg_dl"].combine_first(
        unknown["historical_glucose_mg_dl"]
    )
    result = pd.concat([known, unknown]).sort_index(kind="stable")
    return result.loc[:, OUTPUT_COLUMNS].reset_index(drop=True), len(frame) - len(result)


def prepare_output(frame):
    """Select the public output schema and rename fields for analysis-friendly CSVs."""
    return frame.loc[:, OUTPUT_COLUMNS].rename(columns=EXPORT_RENAMES).copy()


def process_file(path, participant_id=None):
    """Read and normalize one file, returning its data, metrics, and audit rows.

    Deduplication is deliberately deferred to collapse_timestamp_rows(), because
    another file for the same participant may contain newer or higher-priority
    readings for the same timestamp.
    """
    started = perf_counter()
    frame, rejected, delimiter, unit, participant_id = read_export(path, participant_id)
    frame = normalize_values(frame, path.name)
    issues = collect_quality_issues(frame)
    report = {
        "participant_id": participant_id,
        "source_file": path.name,
        "processing_seconds": perf_counter() - started,
        "delimiter": {";": "semicolon", "\t": "tab", ",": "comma"}[delimiter],
        "carbohydrate_unit": unit,
        "accepted_rows": len(frame),
        "output_rows": len(frame),
        "conflicts": 0,
        "rejected_rows": len(rejected),
        "invalid_timestamps": int(frame["invalid_timestamp"].sum()),
        "outside_filename_dates": int(frame["outside_filename_dates"].sum()),
        "historical_glucose_readings": int(frame["historical_glucose_mg_dl"].notna().sum()),
        "invalid_numeric_cells": int(
            frame[[f"{column}_invalid_numeric" for column in NUMERIC_COLUMNS]].sum().sum()
        ),
    }
    return frame, report, rejected, issues


def write_text_report(destination, reports, rejected_rows, quality_issues, dedup_summary, discovered_count):
    """Write overall counts, per-file results, deduplication notes, and audit paths."""
    successful = [report for report in reports if not report.get("file_error")]
    failed = [report for report in reports if report.get("file_error")]

    def total(field):
        return sum(int(report.get(field, 0)) for report in successful)

    lines = [
        "HUPA FREESTYLE LIBRE - NORMALIZATION REPORT",
        "=" * 72,
        f"Files discovered:             {discovered_count}",
        f"Files normalized:             {len(successful)}",
        f"Files failed:                 {len(failed)}",
        f"Accepted records:             {total('accepted_rows'):,}",
        f"Rejected records:             {total('rejected_rows'):,}",
        f"Historical glucose readings:  {total('historical_glucose_readings'):,}",
        f"Invalid timestamps:           {total('invalid_timestamps'):,}",
        f"Dates outside filename range: {total('outside_filename_dates'):,}",
        f"Invalid numeric cells:        {total('invalid_numeric_cells'):,}",
        "", "PER-FILE RESULTS", "-" * 72,
    ]

    warning_labels = (
        ("rejected_rows", "rejected rows"),
        ("invalid_timestamps", "invalid timestamps"),
        ("outside_filename_dates", "dates outside filename range"),
        ("invalid_numeric_cells", "invalid numeric cells"),
    )

    for report in reports:
        lines.extend(("", report["source_file"]))

        if report.get("file_error"):
            lines.append(f"  STATUS: FAILED - {report['file_error']}")
            continue

        lines.extend((
            f"  Participant:              {report['participant_id']}",
            f"  Processing time:          {report['processing_seconds']:.2f} seconds",
            f"  Delimiter:                {report['delimiter']}",
            f"  Carbohydrate unit:        {report['carbohydrate_unit']}",
            f"  Accepted / rejected:      {report['accepted_rows']:,} / {report['rejected_rows']:,}",
            f"  Historical glucose:       {report['historical_glucose_readings']:,}",
            f"  Invalid timestamps:       {report['invalid_timestamps']:,}",
            f"  Outside filename dates:   {report['outside_filename_dates']:,}",
            f"  Invalid numeric cells:    {report['invalid_numeric_cells']:,}",
        ))

        warnings = [label for field, label in warning_labels if report[field]]
        lines.append(
            "  Review:                   "
            + (", ".join(warnings) if warnings else "No flagged issues")
        )

    lines.extend((
        "", "ROW-LEVEL AUDIT FILES", "-" * 72,
        f"Rejected rows: {len(rejected_rows):,} (see rejected_rows.csv)",
        f"Quality issues: {len(quality_issues):,} (see quality_issues.csv)",
        "", "DEDUPLICATION", "-" * 72,
        *dedup_summary,
        "", "NOTES", "-" * 72,
        "Files are read in sorted filename order, then in source-row order.",
        "Other fields and strip glucose: last nonmissing value wins.",
        "Glucose: scanned reading wins over historical; last scanned wins among scans.",
        "If no scanned reading exists, the last historical reading is used.",
        "Rows with missing/invalid timestamps are retained and not collapsed.",
        "No glucose interpolation is performed.",
        "Rejected rows and quality issues are in their respective CSV files.", "",
    ))

    destination.write_text("\n".join(lines), encoding="utf-8")


def resolve_directory(path):
    """Resolve a path against the project root unless it is already absolute."""
    root = Path(__file__).resolve().parent.parent
    return path.resolve() if path.is_absolute() else (root / path).resolve()


def main():
    """Coordinate file discovery, per-file normalization, patient merges, and reports."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-i", "--input", type=Path, help="Override INPUT_DIR")
    parser.add_argument("-o", "--output", type=Path, help="Override OUTPUT_DIR")
    parser.add_argument("--reports", type=Path, help="Override REPORTS_DIR")
    args = parser.parse_args()

    input_dir = resolve_directory(
        args.input if args.input is not None else INPUT_DIR
    )
    output_dir = resolve_directory(
        args.output if args.output is not None else OUTPUT_DIR
    )
    reports_dir = resolve_directory(
        args.reports if args.reports is not None else REPORTS_DIR
    )

    directories = [
        input_dir.resolve(),
        output_dir.resolve(),
        reports_dir.resolve(),
    ]

    if len(set(directories)) != 3:
        parser.error("Input, output, and reports directories must be different")

    output_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    patients = sorted(
        path for path in input_dir.iterdir()
        if path.is_dir()
        and re.fullmatch(r"HUPA\d{4}P", path.name, flags=re.I)
        and (path / "free_style_sensor").is_dir()
    )

    patient_files = [
        (patient.name.upper(), path)
        for patient in patients
        for path in sorted((patient / "free_style_sensor").glob("*.csv"))
        if not path.name.endswith("_cgm_normalized.csv")
    ]

    if not patient_files:
        parser.error(
            f"No CSV files found under HUPA####P/free_style_sensor directories in {input_dir}"
        )

    frames, reports, rejected_rows, quality_issues = [], [], [], []

    for file_index, (participant_id, path) in enumerate(patient_files, start=1):
        print(
            f"[{file_index}/{len(patient_files)}] {participant_id}/{path.name}",
            flush=True,
        )

        try:
            frame, report, rejected, issues = process_file(path, participant_id)
        except (OSError, ValueError, csv.Error) as error:
            reports.append({
                "source_file": path.name,
                "file_error": str(error),
            })
            print(f"  FAILED: {error}", flush=True)
            continue

        frames.append(frame)
        reports.append(report)
        rejected_rows.extend(rejected)
        quality_issues.extend(issues)

        warning_labels = (
            ("rejected_rows", "rejected"),
            ("invalid_timestamps", "bad timestamps"),
            ("outside_filename_dates", "out-of-range dates"),
            ("invalid_numeric_cells", "bad numeric cells"),
        )

        warnings = [
            label for field, label in warning_labels if report[field]
        ]
        review = ", ".join(warnings) if warnings else "clean"

        print(
            f"  {report['participant_id']} | "
            f"{report['accepted_rows']:,} accepted / {report['rejected_rows']:,} rejected | "
            f"historical glucose: {report['historical_glucose_readings']:,} | "
            f"{report['processing_seconds']:.2f}s | "
            f"delimiter={report['delimiter']} | carbs={report['carbohydrate_unit']} | "
            f"review: {review}",
            flush=True,
        )

    summary = []

    if frames:
        combined = pd.concat(frames, ignore_index=True)
        collapsed, removed = collapse_timestamp_rows(combined)

        # Emit one normalized file per participant, even when several source files
        # contributed rows for that patient.
        for participant, group in collapsed.groupby("participant_id", sort=True):
            group = prepare_output(group).sort_values(
                "timestamp", kind="stable", na_position="last"
            )
            group.to_csv(
                output_dir / f"{participant}_cgm_normalized.csv",
                index=False,
                date_format=OUTPUT_DATE_FORMAT,
            )

            source_count = int(
                (combined["participant_id"] == participant).sum()
            )
            collapsed_count = source_count - len(group)

            participant_reports = [
                report for report in reports
                if report.get("participant_id") == participant
                and not report.get("file_error")
            ]
            rejected_count = sum(
                report["rejected_rows"] for report in participant_reports
            )

            summary.append(
                f"{participant}: {source_count:,} source rows -> "
                f"{len(group):,} output rows; "
                f"{collapsed_count:,} overlapping rows collapsed"
            )

            print(
                f"  {participant}: {len(participant_reports)} file(s) | "
                f"{source_count:,} accepted | {rejected_count:,} rejected | "
                f"{collapsed_count:,} collapsed | {len(group):,} output rows",
                flush=True,
            )

        prepare_output(collapsed).to_csv(
            reports_dir / "combined_cgm_normalized.csv",
            index=False,
            date_format=OUTPUT_DATE_FORMAT,
        )

        print(
            f"Deduplication: {len(combined):,} -> {len(collapsed):,} "
            f"({removed:,} overlapping rows removed)"
        )

    # Keep detailed row-level audit records in their own CSV files.
    pd.DataFrame(
        rejected_rows, columns=REJECTED_COLUMNS
    ).to_csv(reports_dir / "rejected_rows.csv", index=False)

    pd.DataFrame(
        quality_issues, columns=ISSUE_COLUMNS
    ).to_csv(reports_dir / "quality_issues.csv", index=False)

    # The text report records the per-patient deduplication totals and merge rules.
    for obsolete_name in (
        "normalization_report.csv",
        "conflicting_values.csv",
    ):
        (reports_dir / obsolete_name).unlink(missing_ok=True)

    write_text_report(
        reports_dir / "normalization_report.txt",
        reports,
        rejected_rows,
        quality_issues,
        summary,
        len(patient_files),
    )

    print(
        f"Finished: {len(frames)} files normalized. "
        f"Reports saved to {reports_dir}"
    )


if __name__ == "__main__":
    main()