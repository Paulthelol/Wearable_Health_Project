#!/usr/bin/env python3
"""Normalize HUPA FreeStyle Libre CSV exports and produce quality reports.

Install: pip install pandas
Run:     python normalize_hupa_librelink.py
Override configured paths: python normalize_hupa_librelink.py --input PATH --output PATH --reports PATH

The script preserves valid event rows, flags suspect values, and never fills glucose gaps.
Record IDs are regenerated sequentially from 1 for accepted rows in each source CSV.
"""

import argparse
import csv
import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd


# -----------------------------------------------------------------------------
# Configuration: edit these three paths for your machine.
# Relative paths are interpreted relative to the project root (parent of utils/).
# -----------------------------------------------------------------------------
INPUT_DIR = Path("./datasets/rawData/cgm")
OUTPUT_DIR = Path("./datasets/processedData/cgm")
REPORTS_DIR = Path("./datasets/reports/cgm")

# The 19 fields expected in every export. Field 9 has two valid unit labels.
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
)

# The concise schema shared by individual and combined analytical exports.
OUTPUT_COLUMNS = [
    "participant_id", "timestamp", "record_type",
    "historical_glucose_mg_dl", "scanned_glucose_mg_dl",
    "rapid_insulin_units", "long_insulin_units",
    "carbohydrates_grams", "carbohydrates_portions",
    "strip_glucose_mg_dl", "ketones_mmol_l",
    "meal_insulin_units", "correction_insulin_units",
    "user_changed_insulin_units", "notes",
]

ISSUE_COLUMNS = [
    "participant_id", "source_file", "source_line",
    "field", "issue", "original_value", "normalized_value",
]

REJECTED_COLUMNS = ["source_file", "source_line", "field_count", "reason", "raw_fields"]


def parse_timestamp(value):
    """Parse the known export date formats; return NaT for invalid/empty dates."""
    value = str(value).strip()
    if not value:
        return pd.NaT
    for date_format in DATE_FORMATS:
        try:
            return pd.Timestamp(datetime.strptime(value, date_format))
        except ValueError:
            continue
    return pd.NaT


def filename_date_range(filename):
    """Extract the expected inclusive start/end dates, when present."""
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
    """Locate either supported export schema and its delimiter."""
    for index, line in enumerate(lines[:50]):
        for delimiter in (";", "\t", ","):
            fields = [value.strip() for value in next(csv.reader([line], delimiter=delimiter))]
            if fields[:5] == EXPECTED_HEADERS[:5]:
                return index, delimiter, fields, "legacy"
            if fields[:6] == LIBRELINK_HEADERS[:6]:
                return index, delimiter, fields, "librelink"
    raise ValueError("No recognized Libre or LibreLink header in first 50 lines")


def read_export(path):
    """Map both export layouts to one internal schema without losing carb units."""
    match = re.search(r"HUPA\d+P", path.name, flags=re.I)
    participant_id = match.group(0).upper() if match else path.stem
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
            reason = "Nonempty unnamed final field"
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
        )
        accepted.append(record)

    columns = COLUMN_NAMES + [
        "carbs_grams_original", "carbs_portions_original",
        "participant_id", "source_file", "source_line",
        "carbohydrate_unit", "original_timestamp",
    ]
    return pd.DataFrame(accepted, columns=columns), rejected, delimiter, carbohydrate_unit, participant_id


def normalize_values(frame, carbohydrate_unit, filename):
    """Standardize timestamps and numbers while preserving raw numeric text."""
    for column in ("timestamp", "previous_timestamp", "updated_timestamp"):
        frame[column] = pd.to_datetime(frame[column].map(parse_timestamp), errors="coerce")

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
    """Store row-level validation details separately from analytical data."""
    issues = []
    for row in frame.to_dict("records"):
        context = {key: row[key] for key in (
            "participant_id", "source_file", "source_line"
        )}

        def add(field, issue, original, normalized=""):
            issues.append({**context, "field": field, "issue": issue,
                           "original_value": original, "normalized_value": normalized})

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
    "historical_glucose_mg_dl": "historical_glucose",
    "scanned_glucose_mg_dl": "scanned_glucose",
    "rapid_insulin_units": "rapid_insulin",
    "long_insulin_units": "long_insulin",
    "carbohydrates_grams": "carbs_grams",
    "carbohydrates_portions": "carbs_portions",
    "strip_glucose_mg_dl": "strip_glucose",
    "ketones_mmol_l": "ketones",
    "meal_insulin_units": "meal_insulin",
    "correction_insulin_units": "correction_insulin",
    "user_changed_insulin_units": "user_changed_insulin",
}


def prepare_output(frame):
    """Select and rename the 15 columns used in analytical exports."""
    return frame.loc[:, OUTPUT_COLUMNS].rename(columns=EXPORT_RENAMES).copy()


def process_file(path, output_dir):
    """Normalize one file, write its CSV, and return its quality statistics."""
    frame, rejected, delimiter, unit, participant_id = read_export(path)
    frame = normalize_values(frame, unit, path.name)
    issues = collect_quality_issues(frame)
    analytical = prepare_output(frame)
    analytical.to_csv(
        output_dir / f"{path.stem}_normalized.csv", index=False,
        date_format="%Y-%m-%d %H:%M:%S",
    )
    report = {
        "participant_id": participant_id,
        "source_file": path.name,
        "delimiter": {";": "semicolon", "\t": "tab", ",": "comma"}[delimiter],
        "carbohydrate_unit": unit,
        "accepted_rows": len(frame),
        "rejected_rows": len(rejected),
        "invalid_timestamps": int(frame["invalid_timestamp"].sum()),
        "outside_filename_dates": int(frame["outside_filename_dates"].sum()),
        "historical_glucose_readings": int(frame["historical_glucose_mg_dl"].notna().sum()),
        "invalid_numeric_cells": int(
            frame[[f"{column}_invalid_numeric" for column in NUMERIC_COLUMNS]].sum().sum()
        ),
    }
    return analytical, report, rejected, issues


def write_text_report(destination, reports, rejected_rows, discovered_count):
    """Write a readable summary alongside the machine-readable CSV reports."""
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
            f"  Delimiter:                {report['delimiter']}",
            f"  Carbohydrate unit:        {report['carbohydrate_unit']}",
            f"  Accepted / rejected:      {report['accepted_rows']:,} / {report['rejected_rows']:,}",
            f"  Historical glucose:       {report['historical_glucose_readings']:,}",
            f"  Invalid timestamps:       {report['invalid_timestamps']:,}",
            f"  Outside filename dates:   {report['outside_filename_dates']:,}",
            f"  Invalid numeric cells:    {report['invalid_numeric_cells']:,}",
        ))
        warnings = [label for field, label in warning_labels if report[field]]
        lines.append("  Review:                   " + (", ".join(warnings) if warnings else "No flagged issues"))

    lines.extend(("", "REJECTED RECORDS", "-" * 72))
    if rejected_rows:
        for row in rejected_rows:
            lines.extend((
                f"{row['source_file']}, line {row['source_line']}: {row['reason']} "
                f"(fields: {row['field_count']})",
                f"  Raw fields: {row['raw_fields']}",
            ))
    else:
        lines.append("None.")
    lines.extend((
        "", "NOTES", "-" * 72,
        "Dates outside filename range and invalid numeric values are flagged, not discarded.",
        "No missing glucose readings are interpolated.",
        "See normalization_report.csv, quality_issues.csv and rejected_rows.csv for details.", "",
    ))
    destination.write_text("\n".join(lines), encoding="utf-8")


def resolve_directory(path):
    """Resolve relative paths from the project root, assuming script is in utils/."""
    root = Path(__file__).resolve().parent.parent
    return path.resolve() if path.is_absolute() else (root / path).resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Override INPUT_DIR")
    parser.add_argument("--output", type=Path, help="Override OUTPUT_DIR")
    parser.add_argument("--reports", type=Path, help="Override REPORTS_DIR")
    args = parser.parse_args()

    input_dir = resolve_directory(args.input if args.input is not None else INPUT_DIR)
    output_dir = resolve_directory(args.output if args.output is not None else OUTPUT_DIR)
    reports_dir = resolve_directory(args.reports if args.reports is not None else REPORTS_DIR)
    directories = [input_dir.resolve(), output_dir.resolve(), reports_dir.resolve()]
    if len(set(directories)) != len(directories):
        parser.error("Input, output, and reports directories must be different")
    output_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    paths = sorted(
        path for path in input_dir.glob("HUPA*.csv")
        if not path.name.endswith("_normalized.csv")
    )
    if not paths:
        parser.error("No HUPA*.csv files found in input directory")

    frames, reports, rejected_rows, quality_issues = [], [], [], []
    for path in paths:
        try:
            frame, report, rejected, issues = process_file(path, output_dir)
        except (OSError, ValueError, csv.Error) as error:
            reports.append({"source_file": path.name, "file_error": str(error)})
            print(f"ERROR {path.name}: {error}")
            continue
        frames.append(frame)
        reports.append(report)
        rejected_rows.extend(rejected)
        quality_issues.extend(issues)
        print(f"{path.name}: {report['accepted_rows']} accepted, {report['rejected_rows']} rejected")

    if frames:
        pd.concat(frames, ignore_index=True).to_csv(
            reports_dir / "hupa_combined_normalized.csv", index=False,
            date_format="%Y-%m-%d %H:%M:%S",
        )
    pd.DataFrame(reports).to_csv(reports_dir / "normalization_report.csv", index=False)
    pd.DataFrame(rejected_rows, columns=REJECTED_COLUMNS).to_csv(
        reports_dir / "rejected_rows.csv", index=False,
    )
    pd.DataFrame(quality_issues, columns=ISSUE_COLUMNS).to_csv(
        reports_dir / "quality_issues.csv", index=False,
    )
    write_text_report(reports_dir / "normalization_report.txt", reports, rejected_rows, len(paths))
    print(f"Finished: {len(frames)} files normalized. Reports saved to {reports_dir}")


if __name__ == "__main__":
    main()
