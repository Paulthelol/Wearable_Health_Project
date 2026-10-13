"""Normalize HUPA FreeStyle Libre CSV exports and produce quality reports.

Install: pip install pandas
Run:     python normalize_hupa.py
Override configured paths: python normalize_hupa.py --input PATH --output PATH --reports PATH

The script preserves valid event rows, flags suspect values, and never fills glucose gaps.
"""

import argparse
import csv
import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd


# -----------------------------------------------------------------------------
# Configuration: edit these three paths for your machine.
# Relative paths are interpreted relative to this script, not the terminal.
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
    "carbohydrates_original",
]

DATE_FORMATS = (
    "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M",
    "%d/%m/%y %H:%M:%S", "%d/%m/%y %H:%M",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
)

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


def read_export(path):
    """Read one export, retaining valid rows and recording malformed ones."""
    participant_match = re.search(r"HUPA\d+P", path.name, flags=re.I)
    participant_id = participant_match.group(0).upper() if participant_match else path.stem

    # The first line is metadata; the second line contains the actual headers.
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as source:
        lines = source.readlines()
    if len(lines) < 2:
        raise ValueError("Missing second-line column header")

    delimiter = ";" if lines[1].count(";") > lines[1].count("\t") else "\t"
    header = [field.strip() for field in next(csv.reader([lines[1]], delimiter=delimiter))]
    valid_carbohydrate_headers = ("Carbohidratos (gramos)", "Carbohidratos (raciones)")
    if (len(header) < 19 or header[:8] != EXPECTED_HEADERS[:8]
            or header[8] not in valid_carbohydrate_headers
            or header[9:19] != EXPECTED_HEADERS[9:19]):
        raise ValueError(f"Unexpected 19-column header: {header[:19]!r}")
    if any(field.strip() for field in header[19:]):
        raise ValueError("Unexpected nonempty header columns after field 19")

    carbohydrate_unit = "grams" if header[8].endswith("(gramos)") else "portions"
    accepted, rejected = [], []
    for line_number, row in enumerate(csv.reader(lines[2:], delimiter=delimiter), start=3):
        if not any(field.strip() for field in row):
            continue
        # Extra trailing empty delimiters are harmless; extra *values* are not.
        if len(row) < 19 or any(field.strip() for field in row[19:]):
            rejected.append({
                "source_file": path.name, "source_line": line_number,
                "field_count": len(row), "reason": "Short row or nonempty extra fields",
                "raw_fields": repr(row),
            })
            continue

        record = dict(zip(COLUMN_NAMES, (field.strip() for field in row[:19])))
        record.update(
            participant_id=participant_id, source_file=path.name,
            source_line=line_number, carbohydrate_unit=carbohydrate_unit,
            original_timestamp=record["timestamp"],
        )
        accepted.append(record)

    columns = COLUMN_NAMES + [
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
    frame["carbohydrates_grams"] = (
        frame["carbohydrates_original"] if carbohydrate_unit == "grams" else float("nan")
    )
    frame["carbohydrates_portions"] = (
        frame["carbohydrates_original"] if carbohydrate_unit == "portions" else float("nan")
    )
    return frame.drop(columns="carbohydrates_original")


def process_file(path, output_dir):
    """Normalize one file, write its CSV, and return its quality statistics."""
    frame, rejected, delimiter, unit, participant_id = read_export(path)
    frame = normalize_values(frame, unit, path.name)
    frame.to_csv(
        output_dir / f"{path.stem}_normalized.csv", index=False,
        date_format="%Y-%m-%d %H:%M:%S",
    )
    report = {
        "participant_id": participant_id,
        "source_file": path.name,
        "delimiter": "semicolon" if delimiter == ";" else "tab",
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
    return frame, report, rejected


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
        "See normalization_report.csv and rejected_rows.csv for machine-readable details.", "",
    ))
    destination.write_text("\n".join(lines), encoding="utf-8")


def resolve_directory(path: Path) -> Path:
    """Resolve relative paths from the project root."""
    project_root = Path(__file__).resolve().parent.parent

    if path.is_absolute():
        return path

    return (project_root / path).resolve()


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

    frames, reports, rejected_rows = [], [], []
    for path in paths:
        try:
            frame, report, rejected = process_file(path, output_dir)
        except (OSError, ValueError, csv.Error) as error:
            reports.append({"source_file": path.name, "file_error": str(error)})
            print(f"ERROR {path.name}: {error}")
            continue
        frames.append(frame)
        reports.append(report)
        rejected_rows.extend(rejected)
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
    write_text_report(reports_dir / "normalization_report.txt", reports, rejected_rows, len(paths))
    print(f"Finished: {len(frames)} files normalized. Reports saved to {reports_dir}")


if __name__ == "__main__":
    main()
