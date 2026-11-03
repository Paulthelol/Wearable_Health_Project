"""Normalize Libre/LibreLink CGM exports into consistent patient-level CSV files.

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


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Relative paths are resolved from the project root (the parent of utils/).
INPUT_DIR = Path("./datasets/rawData/cgm")
OUTPUT_DIR = Path("./datasets/processedData/cgm")
REPORTS_DIR = Path("./datasets/reports/cgm")
OUTPUT_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


# Legacy Libre export field labels. The carbohydrate header accepts either unit.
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

# Internal column names corresponding to the legacy export fields.
COLUMN_NAMES = [
    "record_id", "timestamp", "record_type", "historical_glucose_mg_dl",
    "scanned_glucose_mg_dl", "rapid_insulin_non_numeric", "rapid_insulin_units",
    "food_non_numeric", "carbohydrates_original", "long_insulin_non_numeric",
    "long_insulin_units", "notes", "strip_glucose_mg_dl", "ketones_mmol_l",
    "meal_insulin_units", "correction_insulin_units", "user_changed_insulin_units",
    "previous_timestamp", "updated_timestamp",
]

# Fields that should be interpreted as numeric values.
NUMERIC_COLUMNS = [
    "historical_glucose_mg_dl", "scanned_glucose_mg_dl", "rapid_insulin_units",
    "long_insulin_units", "strip_glucose_mg_dl", "ketones_mmol_l",
    "meal_insulin_units", "correction_insulin_units", "user_changed_insulin_units",
    "carbs_grams_original", "carbs_portions_original",
]

# Timestamp formats encountered in Libre and LibreLink exports.
DATE_FORMATS = (
    "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M",
    "%d/%m/%y %H:%M:%S", "%d/%m/%y %H:%M",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
    "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M",
    "%d-%m-%y %H:%M:%S", "%d-%m-%y %H:%M",
)

# Final analytical schema shared by patient-level and combined output files.
OUTPUT_COLUMNS = [
    "participant_id", "timestamp", "record_type",
    "glucose", "strip_glucose_mg_dl",
    "rapid_insulin_units", "long_insulin_units",
    "carbohydrates_grams", "carbohydrates_portions",
    "ketones_mmol_l",
    "meal_insulin_units", "correction_insulin_units",
    "user_changed_insulin_units",
]

# Columns used by the quality-issue and rejected-row audit files.
ISSUE_COLUMNS = [
    "participant_id", "source_file", "source_line",
    "field", "issue", "original_value", "normalized_value",
]
REJECTED_COLUMNS = [
    "source_file", "source_line", "field_count", "reason", "raw_fields",
]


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

# Shorter names used in the final analytical CSV files.
EXPORT_RENAMES = {
    "strip_glucose_mg_dl": "strip_glucose",
    "rapid_insulin_units": "rapid_insulin",
    "long_insulin_units": "long_insulin",
    "carbohydrates_grams": "carbs_grams",
    "carbohydrates_portions": "carbs_portions",
    "ketones_mmol_l": "ketones",
    "meal_insulin_units": "meal_insulin",
    "correction_insulin_units": "correction_insulin",
    "user_changed_insulin_units": "user_changed_insulin",
}


# ---------------------------------------------------------------------------
# Timestamp and file-format helpers
# ---------------------------------------------------------------------------

def parse_timestamp(value):
    """Parse one timestamp using supported formats; return NaT if invalid."""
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
    """Parse a timestamp column efficiently, parsing each distinct value once."""
    raw = values.astype(str).str.strip()
    unique = pd.Series(raw.unique(), dtype="str")
    parsed = pd.Series(
        pd.NaT,
        index=unique.index,
        dtype="datetime64[ns]",
    )

    for date_format in DATE_FORMATS:
        pending = parsed.isna() & unique.ne("")

        if not pending.any():
            break

        parsed.loc[pending] = pd.to_datetime(
            unique.loc[pending],
            format=date_format,
            errors="coerce",
        )

    return raw.map(dict(zip(unique, parsed)))


def filename_date_range(filename):
    """Extract the start/end dates encoded in a filename, if present."""
    match = re.search(
        r"(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})",
        filename,
    )

    if not match:
        return None, None

    return pd.Timestamp(match.group(1)), pd.Timestamp(match.group(2))


def find_header(lines):
    """Identify a supported Libre/LibreLink header and its delimiter."""
    for index, line in enumerate(lines[:50]):
        for delimiter in (";", "\t", ","):
            fields = [
                value.strip()
                for value in next(csv.reader([line], delimiter=delimiter))
            ]

            if fields[:5] == EXPECTED_HEADERS[:5]:
                return index, delimiter, fields, "legacy"

            if fields[:6] == LIBRELINK_HEADERS[:6]:
                return index, delimiter, fields, "librelink"

    raise ValueError("No recognized Libre or LibreLink header in first 50 lines")


# ---------------------------------------------------------------------------
# Reading source files
# ---------------------------------------------------------------------------

def read_export(path):
    """Read one CSV into the shared internal schema.

    Supports legacy Libre and LibreLink exports. Separates carbohydrate grams
    and portions, identifies the participant, and collects malformed rows for
    the rejection report. Value normalization and duplicate merging happen later.
    """
    match = re.search(r"HUPA\d+P", path.name, flags=re.I)
    participant_id = match.group(0).upper() if match else path.stem

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
        newline="",
    ) as source:
        lines = source.readlines()

    header_index, delimiter, header, schema = find_header(lines)

    # Validate the header and determine how carbohydrate values are represented.
    if schema == "legacy":
        valid_carbs = (
            "Carbohidratos (gramos)",
            "Carbohidratos (raciones)",
        )

        if (
            len(header) < 18
            or header[:8] != EXPECTED_HEADERS[:8]
            or header[8] not in valid_carbs
            or header[9:18] != EXPECTED_HEADERS[9:18]
        ):
            raise ValueError(f"Unexpected legacy header: {header[:19]!r}")

        last = header[18] if len(header) > 18 else ""

        if last not in ("", EXPECTED_HEADERS[18]):
            raise ValueError(f"Unexpected final header: {last!r}")

        expected_count = 19
        carbohydrate_unit = (
            "grams" if header[8].endswith("(gramos)") else "portions"
        )

    else:
        if header[:19] != LIBRELINK_HEADERS:
            raise ValueError(f"Unexpected LibreLink header: {header[:19]!r}")

        expected_count = 19
        carbohydrate_unit = "both"

    if any(value.strip() for value in header[expected_count:]):
        raise ValueError("Unexpected nonempty header fields after core columns")

    accepted = []
    rejected = []

    # Read records while keeping source line numbers for audit reporting.
    for line_number, row in enumerate(
        csv.reader(lines[header_index + 1:], delimiter=delimiter),
        start=header_index + 2,
    ):
        if not any(value.strip() for value in row):
            continue

        # Reject malformed rows rather than silently misaligning their fields.
        if (
            len(row) > expected_count
            and any(value.strip() for value in row[expected_count:])
        ):
            reason = "Unexpected nonempty extra fields"

        elif schema == "librelink" and len(row) < 19:
            reason = "Incomplete LibreLink record"

        elif schema == "legacy" and len(row) < 18:
            reason = "Incomplete legacy record"

        elif schema == "legacy" and len(row) == 18 and last:
            reason = "Missing named final field"

        elif (
            schema == "legacy"
            and not last
            and len(row) >= 19
            and row[18].strip()
        ):
            # Recover genuine records with unexpected clock metadata only when
            # their record ID and timestamp look valid.
            if not row[0].strip() or pd.isna(parse_timestamp(row[1])):
                reason = (
                    "Nonempty unnamed final field without valid record ID/timestamp"
                )
            else:
                reason = None

        else:
            reason = None

        if reason:
            rejected.append({
                "source_file": path.name,
                "source_line": line_number,
                "field_count": len(row),
                "reason": reason,
                "raw_fields": repr(row),
            })
            continue

        row = [value.strip() for value in row[:19]]

        if schema == "legacy":
            row += [""] * (19 - len(row))
            record = dict(zip(COLUMN_NAMES, row))

            # Preserve the original carbohydrate unit; do not convert it.
            record["carbs_grams_original"] = (
                row[8] if carbohydrate_unit == "grams" else ""
            )
            record["carbs_portions_original"] = (
                row[8] if carbohydrate_unit == "portions" else ""
            )

        else:
            # LibreLink lacks the legacy record ID and clock-change fields.
            record = dict.fromkeys(COLUMN_NAMES, "")

            mapping = {
                "timestamp": 2,
                "record_type": 3,
                "historical_glucose_mg_dl": 4,
                "scanned_glucose_mg_dl": 5,
                "rapid_insulin_non_numeric": 6,
                "rapid_insulin_units": 7,
                "food_non_numeric": 8,
                "long_insulin_non_numeric": 11,
                "long_insulin_units": 12,
                "notes": 13,
                "strip_glucose_mg_dl": 14,
                "ketones_mmol_l": 15,
                "meal_insulin_units": 16,
                "correction_insulin_units": 17,
                "user_changed_insulin_units": 18,
            }

            for name, position in mapping.items():
                record[name] = row[position]

            record["carbs_grams_original"] = row[9]
            record["carbs_portions_original"] = row[10]
            record["record_id"] = ""

        # Retain provenance so results can be traced to their original records.
        record.update(
            participant_id=participant_id,
            source_file=path.name,
            source_line=line_number,
            carbohydrate_unit=carbohydrate_unit,
            original_timestamp=record["timestamp"],
            unexpected_final_field=(
                row[18]
                if schema == "legacy" and not last and row[18]
                else ""
            ),
        )

        accepted.append(record)

    columns = COLUMN_NAMES + [
        "carbs_grams_original",
        "carbs_portions_original",
        "participant_id",
        "source_file",
        "source_line",
        "carbohydrate_unit",
        "original_timestamp",
        "unexpected_final_field",
    ]

    return (
        pd.DataFrame(accepted, columns=columns),
        rejected,
        delimiter,
        carbohydrate_unit,
        participant_id,
    )


# ---------------------------------------------------------------------------
# Value normalization and quality checks
# ---------------------------------------------------------------------------

def normalize_values(frame, filename):
    """Convert timestamps and numeric fields and mark suspicious source values.

    Invalid values are flagged for reporting. Their raw text is retained in
    helper columns for audit purposes. Carbohydrate units are not guessed or
    converted between grams and portions.
    """
    for column in ("timestamp", "previous_timestamp", "updated_timestamp"):
        frame[column] = parse_timestamp_column(frame[column])

    frame["invalid_timestamp"] = (
        frame["original_timestamp"].ne("")
        & frame["timestamp"].isna()
    )

    frame["outside_filename_dates"] = False
    start, end = filename_date_range(filename)

    if start is not None:
        frame["outside_filename_dates"] = frame["timestamp"].notna() & (
            (frame["timestamp"] < start)
            | (frame["timestamp"] >= end + timedelta(days=1))
        )

    # Convert numeric strings, accepting commas as decimal separators.
    for column in NUMERIC_COLUMNS:
        frame[f"{column}_raw"] = frame[column]
        raw = frame[column].astype(str).str.strip()

        values = pd.to_numeric(
            raw.str.replace(",", ".", regex=False),
            errors="coerce",
        )

        frame[f"{column}_invalid_numeric"] = raw.ne("") & values.isna()
        frame[column] = values

    # Preserve the two carbohydrate units independently.
    frame["carbohydrates_grams"] = frame["carbs_grams_original"]
    frame["carbohydrates_portions"] = frame["carbs_portions_original"]

    return frame


def collect_quality_issues(frame):
    """Collect invalid timestamps, invalid numbers, and date-range anomalies."""
    issues = []

    for row in frame.to_dict("records"):
        context = {
            key: row[key]
            for key in ("participant_id", "source_file", "source_line")
        }

        def add(field, issue, original, normalized=""):
            issues.append({
                **context,
                "field": field,
                "issue": issue,
                "original_value": original,
                "normalized_value": normalized,
            })

        if row["unexpected_final_field"]:
            add(
                "updated_timestamp",
                "unexpected_final_field",
                row["unexpected_final_field"],
                row["updated_timestamp"],
            )

        if row["invalid_timestamp"]:
            add(
                "timestamp",
                "invalid_timestamp",
                row["original_timestamp"],
            )

        if row["outside_filename_dates"]:
            add(
                "timestamp",
                "outside_filename_dates",
                row["original_timestamp"],
                row["timestamp"],
            )

        for column in NUMERIC_COLUMNS:
            if row[f"{column}_invalid_numeric"]:
                add(
                    column,
                    "invalid_numeric",
                    row[f"{column}_raw"],
                )

    return issues


# ---------------------------------------------------------------------------
# Duplicate timestamp merging
# ---------------------------------------------------------------------------

def collapse_timestamp_rows(frame):
    """Merge duplicate participant/timestamp rows after every file is loaded.

    Rows are processed in sorted filename order and then source-row order.

    Priority rules:
      1. For fields other than glucose, keep the last nonmissing value.
         Missing values in a later row do not erase earlier nonmissing values.
      2. For glucose, scanned glucose takes priority over historical glucose.
         If any matching row has a scanned reading, use the last scanned reading.
      3. If no scanned reading exists, use the last historical glucose reading.
      4. Strip glucose is merged using the last-nonmissing rule and remains a
         separate column. It never replaces scanned or historical glucose.
      5. Rows without valid timestamps cannot be matched reliably, so each is
         retained individually rather than collapsed.

    Returns the merged analytical frame and the number of rows removed.
    """
    frame = frame.copy()

    # Treat blank record types as missing so earlier values can be preserved.
    frame["record_type"] = frame["record_type"].replace(
        r"^\s*$",
        pd.NA,
        regex=True,
    )

    import numpy as np

    # Ignore nonpositive or non-finite strip glucose readings, but do not use
    # strip glucose to fill or override the main glucose field.
    strip = pd.to_numeric(frame["strip_glucose_mg_dl"], errors="coerce")
    frame["strip_glucose_mg_dl"] = strip.where(
        np.isfinite(strip) & strip.gt(0)
    )

    # Keep historical and scanned readings separate until all files have been
    # merged. This ensures scanned-glucose priority works across source files.
    value_fields = [
        column for column in OUTPUT_COLUMNS
        if column not in ("participant_id", "timestamp", "glucose")
    ]

    internal_glucose_fields = [
        "historical_glucose_mg_dl",
        "scanned_glucose_mg_dl",
    ]

    merge_fields = [*value_fields, *internal_glucose_fields]
    selected = ["participant_id", "timestamp", *merge_fields]
    valid = frame["timestamp"].notna()

    # Rows with valid timestamps can be grouped and merged.
    known = frame.loc[valid, selected].copy()

    # Forward-fill within each timestamp group: the last nonmissing value
    # wins, while missing values in later files do not erase earlier values.
    known[merge_fields] = known.groupby(
        ["participant_id", "timestamp"],
        sort=False,
        dropna=False,
    )[merge_fields].ffill()

    # Keep one row for each participant/timestamp, retaining the last row.
    known = known.drop_duplicates(
        ["participant_id", "timestamp"],
        keep="last",
    )

    # Scanned glucose has priority; historical glucose is the fallback.
    known["glucose"] = known["scanned_glucose_mg_dl"].combine_first(
        known["historical_glucose_mg_dl"]
    )

    # Invalid/missing timestamps are not safe to deduplicate. Keep each row.
    unknown = frame.loc[~valid, selected].copy()
    unknown["glucose"] = unknown["scanned_glucose_mg_dl"].combine_first(
        unknown["historical_glucose_mg_dl"]
    )

    # Recombine rows in their original relative order and return the public
    # schema, excluding internal source-glucose helper columns.
    result = pd.concat([known, unknown]).sort_index(kind="stable")

    return (
        result.loc[:, OUTPUT_COLUMNS].reset_index(drop=True),
        len(frame) - len(result),
    )


def prepare_output(frame):
    """Select the final CSV columns and rename them for easier analysis."""
    return frame.loc[:, OUTPUT_COLUMNS].rename(
        columns=EXPORT_RENAMES
    ).copy()


# ---------------------------------------------------------------------------
# Per-file processing and reporting
# ---------------------------------------------------------------------------

def process_file(path):
    """Read, normalize, and quality-check one source file.

    Duplicate timestamp merging is deferred until all files are loaded. This
    allows multiple exports for the same participant to be merged consistently.
    Returns the normalized rows, a per-file summary, rejected rows, and issues.
    """
    started = perf_counter()

    frame, rejected, delimiter, unit, participant_id = read_export(path)
    frame = normalize_values(frame, path.name)
    issues = collect_quality_issues(frame)

    report = {
        "participant_id": participant_id,
        "source_file": path.name,
        "processing_seconds": perf_counter() - started,
        "delimiter": {
            ";": "semicolon",
            "\t": "tab",
            ",": "comma",
        }[delimiter],
        "carbohydrate_unit": unit,
        "accepted_rows": len(frame),
        "output_rows": len(frame),
        "conflicts": 0,
        "rejected_rows": len(rejected),
        "invalid_timestamps": int(frame["invalid_timestamp"].sum()),
        "outside_filename_dates": int(frame["outside_filename_dates"].sum()),
        "historical_glucose_readings": int(
            frame["historical_glucose_mg_dl"].notna().sum()
        ),
        "invalid_numeric_cells": int(
            frame[
                [f"{column}_invalid_numeric" for column in NUMERIC_COLUMNS]
            ].sum().sum()
        ),
    }

    return frame, report, rejected, issues


def write_text_report(
    destination,
    reports,
    rejected_rows,
    quality_issues,
    dedup_summary,
    discovered_count,
):
    """Write file-level metrics, merge rules, and audit-file references."""
    successful = [
        report for report in reports
        if not report.get("file_error")
    ]
    failed = [
        report for report in reports
        if report.get("file_error")
    ]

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
        f"Dates outside filename range:  {total('outside_filename_dates'):,}",
        f"Invalid numeric cells:        {total('invalid_numeric_cells'):,}",
        "",
        "PER-FILE RESULTS",
        "-" * 72,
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

        warnings = [
            label for field, label in warning_labels
            if report[field]
        ]

        lines.append(
            "  Review:                   "
            + (", ".join(warnings) if warnings else "No flagged issues")
        )

    lines.extend((
        "",
        "ROW-LEVEL AUDIT FILES",
        "-" * 72,
        f"Rejected rows: {len(rejected_rows):,} (see rejected_rows.csv)",
        f"Quality issues: {len(quality_issues):,} (see quality_issues.csv)",
        "",
        "DEDUPLICATION",
        "-" * 72,
        *dedup_summary,
        "",
        "NOTES",
        "-" * 72,
        "Files are read in sorted filename order, then in source-row order.",
        "Other fields and strip glucose: last nonmissing value wins.",
        "Glucose: scanned reading wins over historical; last scanned wins among scans.",
        "If no scanned reading exists, the last historical reading is used.",
        "Rows with missing/invalid timestamps are retained and not collapsed.",
        "No glucose interpolation is performed.",
        "Rejected rows and quality issues are in their respective CSV files.",
        "",
    ))

    destination.write_text("\n".join(lines), encoding="utf-8")


def resolve_directory(path):
    """Resolve a directory against the project root unless it is absolute."""
    root = Path(__file__).resolve().parent.parent

    return path.resolve() if path.is_absolute() else (root / path).resolve()


# ---------------------------------------------------------------------------
# Main normalization workflow
# ---------------------------------------------------------------------------

def main():
    """Coordinate file discovery, normalization, merging, and report generation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Override INPUT_DIR")
    parser.add_argument("--output", type=Path, help="Override OUTPUT_DIR")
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

    # Prevent outputs or reports from being written into the input directory.
    directories = [
        input_dir.resolve(),
        output_dir.resolve(),
        reports_dir.resolve(),
    ]

    if len(set(directories)) != len(directories):
        parser.error("Input, output, and reports directories must be different")

    output_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    # Sorting makes the merge priority deterministic: later filenames have
    # priority when selecting the last nonmissing value of a field.
    paths = sorted(
        path for path in input_dir.glob("HUPA*.csv")
        if not path.name.endswith("_cgm_normalized.csv")
    )

    if not paths:
        parser.error("No HUPA*.csv files found in input directory")

    frames = []
    reports = []
    rejected_rows = []
    quality_issues = []

    # Process each source independently first; cross-file merging happens later.
    for file_index, path in enumerate(paths, start=1):
        print(f"[{file_index}/{len(paths)}] {path.name}", flush=True)

        try:
            frame, report, rejected, issues = process_file(path)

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
            label for field, label in warning_labels
            if report[field]
        ]
        review = ", ".join(warnings) if warnings else "clean"

        # Keep terminal output compact: one summary line per source file.
        print(
            f"  {report['participant_id']} | "
            f"{report['accepted_rows']:,} accepted / "
            f"{report['rejected_rows']:,} rejected | "
            f"historical glucose: "
            f"{report['historical_glucose_readings']:,} | "
            f"{report['processing_seconds']:.2f}s | "
            f"delimiter={report['delimiter']} | "
            f"carbs={report['carbohydrate_unit']} | "
            f"review: {review}",
            flush=True,
        )

    summary = []

    if frames:
        # Combine every successfully processed file before deduplication so
        # readings from multiple files for the same participant are considered.
        combined = pd.concat(frames, ignore_index=True)
        collapsed, removed = collapse_timestamp_rows(combined)

        # Produce exactly one normalized CSV per participant.
        for participant, group in collapsed.groupby(
            "participant_id",
            sort=True,
        ):
            group = prepare_output(group).sort_values(
                "timestamp",
                kind="stable",
                na_position="last",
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
                if (
                    report.get("participant_id") == participant
                    and not report.get("file_error")
                )
            ]

            rejected_count = sum(
                report["rejected_rows"]
                for report in participant_reports
            )

            summary.append(
                f"{participant}: {source_count:,} source rows -> "
                f"{len(group):,} output rows; "
                f"{collapsed_count:,} overlapping rows collapsed"
            )

            print(
                f"  {participant}: {len(participant_reports)} file(s) | "
                f"{source_count:,} accepted | "
                f"{rejected_count:,} rejected | "
                f"{collapsed_count:,} collapsed | "
                f"{len(group):,} output rows",
                flush=True,
            )

        # Write the combined normalized dataset in addition to patient files.
        prepare_output(collapsed).to_csv(
            reports_dir / "combined_cgm_normalized.csv",
            index=False,
            date_format=OUTPUT_DATE_FORMAT,
        )

        print(
            f"Deduplication: {len(combined):,} -> {len(collapsed):,} "
            f"({removed:,} overlapping rows removed)"
        )

    # Write row-level audit files for rejected input and quality issues.
    pd.DataFrame(
        rejected_rows,
        columns=REJECTED_COLUMNS,
    ).to_csv(
        reports_dir / "rejected_rows.csv",
        index=False,
    )

    pd.DataFrame(
        quality_issues,
        columns=ISSUE_COLUMNS,
    ).to_csv(
        reports_dir / "quality_issues.csv",
        index=False,
    )

    # Remove obsolete reports from older script versions.
    for obsolete_name in (
        "normalization_report.csv",
        "conflicting_values.csv",
    ):
        (reports_dir / obsolete_name).unlink(missing_ok=True)

    # Save the detailed text report documenting the processing results.
    write_text_report(
        reports_dir / "normalization_report.txt",
        reports,
        rejected_rows,
        quality_issues,
        summary,
        len(paths),
    )

    print(
        f"Finished: {len(frames)} files normalized. "
        f"Reports saved to {reports_dir}"
    )


if __name__ == "__main__":
    main()