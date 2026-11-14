import argparse
from pathlib import Path
import pandas as pd

# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("datasets/processedData/alignedData")
OUTPUT_DIR = Path("datasets/processedData/segmentedData")
REPORTS_DIR = Path("datasets/reports/segmentedData")

TARGET_COLUMN = "glucose"
TIME_COLUMN = "timestamp"
RETURNED_COLUMNS = [
    "timestamp",
    "glucose",
    "calories",
    "steps",
    "heart_rate",
    "segment",
]

DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%S"
MAX_GAP = "30min"
DELIMITER = ","
ISSUE_COLUMNS = ["source_file", "csv_row", "timestamp", "glucose", "issue", "action"]
# ----------------------------------------------------------------------------


def resolve(path):
    root = Path(__file__).resolve().parent.parent
    return path.resolve() if path.is_absolute() else (root / path).resolve()


def assign_segments(df, target_col, max_gap, time_col, datetime_format, returned_columns,
                    source_file="", issues=None):
    """
    Validate rows, log problems, and segment consecutive valid glucose readings.
    """
    df = df.copy().reset_index(drop=True)
    issues = issues if issues is not None else []
    gap_limit = pd.Timedelta(max_gap)
    if pd.isna(gap_limit) or gap_limit <= pd.Timedelta(0):
        raise ValueError("MAX_GAP must be a positive duration.")

    # Preserve original values and CSV row numbers for reporting.

    df["_csv_row"] = df.index + 2
    df["_raw_time"] = df[time_col]
    df["_raw_glucose"] = df[target_col]
    df[time_col] = pd.to_datetime(df[time_col], format=datetime_format, errors="coerce")
    numeric = pd.to_numeric(df[target_col], errors="coerce")
    invalid_time = df[time_col].isna()
    invalid_numeric = df[target_col].notna() & numeric.isna()
    infinite = numeric.isin([float("inf"), float("-inf")])
    invalid_glucose = invalid_numeric | infinite

    def log(mask, issue, action):
        for _, row in df.loc[mask].iterrows():
            issues.append({
                "source_file": source_file, "csv_row": int(row["_csv_row"]),
                "timestamp": row["_raw_time"], "glucose": row["_raw_glucose"],
                "issue": issue, "action": action,
            })

    log(invalid_time & (df["_raw_time"].isna() | df["_raw_time"].astype(str).str.strip().eq("")), "missing_timestamp", "dropped")
    log(invalid_time & ~(df["_raw_time"].isna() | df["_raw_time"].astype(str).str.strip().eq("")), "invalid_timestamp", "dropped")
    log(invalid_numeric, "failed_glucose_numeric_conversion", "dropped")
    log(infinite, "infinite_glucose", "dropped")
    df = df.loc[~(invalid_time | invalid_glucose)].copy()
    df[target_col] = numeric.loc[df.index]

    # Duplicate timestamps are ambiguous; keep the first source row and log others.

    duplicates = df[time_col].duplicated(keep="first")
    log(duplicates, "duplicate_timestamp", "dropped (first occurrence retained)")
    df = df.loc[~duplicates].sort_values(time_col).reset_index(drop=True)

    # Missing glucose is allowed, but does not count as a glucose measurement.

    valid = df[target_col].notna()
    previous_glucose_time = df[time_col].where(valid).ffill().shift()
    elapsed = df[time_col] - previous_glucose_time
    starts = valid & (previous_glucose_time.isna() | (elapsed > gap_limit))
    df["segment"] = starts.cumsum().where(valid, -1).astype(int)
    log(df["segment"].eq(-1), "missing_glucose", "retained with segment -1")
    df[time_col] = df[time_col].dt.strftime(datetime_format)
    return df[returned_columns].copy()


def process_directory(input_dir, output_dir, reports_dir=REPORTS_DIR):
    """
    Process each CSV independently and save detailed and summary audit reports.
    """
    input_dir = resolve(input_dir)
    output_dir = resolve(output_dir)
    reports_dir = resolve(reports_dir)

    output_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    csv_files = sorted(input_dir.glob("*.csv"))
    issues, summary = [], []
    print(f"Found {len(csv_files)} file(s) to process.\n")
    for path in csv_files:
        print(f"Processing: {path.name}...")
        try:
            df = pd.read_csv(path, sep=DELIMITER)
            missing = [col for col in (TARGET_COLUMN, TIME_COLUMN) if col not in df.columns]
            if missing:
                reason = "missing required column(s): " + ", ".join(missing)
                issues.append({"source_file": path.name, "csv_row": "", "timestamp": "",
                               "glucose": "", "issue": reason, "action": "file skipped"})
                summary.append((path.name, "skipped", len(df), 0, 0, reason))
                print(f"  [Skipped] {reason}")
                continue
            file_issues = []
            result = assign_segments(df, TARGET_COLUMN, MAX_GAP, TIME_COLUMN,
                                     DATETIME_FORMAT, RETURNED_COLUMNS, path.name, file_issues)
            destination = output_dir / f"{path.stem}_segmented.csv"
            result.to_csv(destination, sep=DELIMITER, index=False)
            issues.extend(file_issues)
            dropped = sum(item["action"].startswith("dropped") for item in file_issues)
            summary.append((path.name, "saved", len(df), len(result), dropped,
                            f"{sum(item['issue'] == 'missing_glucose' for item in file_issues)} segment -1 rows"))
            print(f"  [Saved] -> {destination}")
        except (ValueError, KeyError, OSError, pd.errors.ParserError) as error:
            reason = f"{type(error).__name__}: {error}"
            issues.append({"source_file": path.name, "csv_row": "", "timestamp": "",
                           "glucose": "", "issue": reason, "action": "file skipped"})
            summary.append((path.name, "skipped", 0, 0, 0, reason))
            print(f"  [Skipped] {reason}")

    pd.DataFrame(issues, columns=ISSUE_COLUMNS).to_csv(
        reports_dir / "segmentation_issues.csv", index=False
    )
    lines = ["CGM SEGMENTATION REPORT", "=" * 72,
             f"Files discovered: {len(csv_files)}",
             f"Files saved: {sum(row[1] == 'saved' for row in summary)}",
             f"Files skipped: {sum(row[1] == 'skipped' for row in summary)}",
             f"Maximum glucose gap: {MAX_GAP}", f"Timestamp format: {DATETIME_FORMAT}",
             f"Total issue entries: {len(issues)}", "",
             "ISSUE COUNTS", "-" * 72]
    counts = pd.Series([item["issue"] for item in issues]).value_counts()
    lines.extend(f"{issue}: {count}" for issue, count in counts.items())
    if counts.empty:
        lines.append("None")
    lines.extend(["", "PER-FILE RESULTS", "-" * 72])
    for name, status, input_rows, output_rows, dropped, detail in summary:
        lines.extend([
            "", name,
            f"  Status:        {status}",
            f"  Input rows:    {input_rows:,}",
            f"  Output rows:   {output_rows:,}",
            f"  Dropped rows:  {dropped:,}",
            f"  Details:       {detail}",
        ])
    lines.extend([
        "", "NOTES", "-" * 72,
        "Detailed source rows and reasons: segmentation_issues.csv",
        "Rows with missing glucose are retained as segment -1.",
        "Missing/invalid timestamps, invalid glucose, and later duplicate timestamps are dropped.",
        "Gaps are calculated between valid glucose readings, not intervening event rows.",
    ])
    (reports_dir / "segmentation_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nProcessing complete. Reports saved to {reports_dir}")


def main():
    parser = argparse.ArgumentParser(description="Segment aligned glucose datasets.")
    parser.add_argument("-i", "--input", type=Path, default=INPUT_DIR, help="Aligned CSV directory")
    parser.add_argument("-o", "--output", type=Path, default=OUTPUT_DIR, help="Segmented CSV directory")
    parser.add_argument("--reports", type=Path, default=REPORTS_DIR, help="Segmentation report directory")
    args = parser.parse_args()
    process_directory(args.input, args.output, args.reports)


if __name__ == "__main__":
    main()
