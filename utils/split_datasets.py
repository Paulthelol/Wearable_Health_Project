"""Split time-series datasets into trainingData and testingData.

For each CSV in datasets/initialData:
  1. Sort rows by time and trim the dataset to at most MAX_DAYS, measured
     from that dataset's first timestamp.
  2. Rows in the first TEST_DAYS go to testingData.
  3. All remaining (trimmed) rows go to trainingData.

Output files keep the original file name and format (same delimiter, same
columns, same timestamp text):
  datasets/processedData/trainingData/<name>.csv
  datasets/processedData/testingData/<name>.csv
"""

import argparse
from pathlib import Path

import pandas as pd

# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("datasets/initialData")
OUTPUT_DIR = Path("datasets/processedData")
SEPARATOR = ";"
TIMESTAMP_COLUMN = "time"
MAX_DAYS = 14
TEST_DAYS = 2
# ----------------------------------------------------------------------------


def split_dataset(
    df: pd.DataFrame,
    timestamp_column: str = TIMESTAMP_COLUMN,
    max_days: int = MAX_DAYS,
    test_days: int = TEST_DAYS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (train, test) after trimming df to at most max_days.

    test is the first test_days of data; train is everything after that,
    up to max_days from the start.
    """
    if timestamp_column not in df.columns:
        raise KeyError(
            f"Column '{timestamp_column}' not found. Columns: {list(df.columns)}"
        )

    # Timestamps are parsed only to decide where to cut. The original text in
    # the column is left untouched, so the output matches the input format.
    ts = pd.to_datetime(df[timestamp_column], errors="coerce")

    bad_rows = int(ts.isna().sum())
    if bad_rows:
        print(f"  warning: dropping {bad_rows} row(s) with unreadable timestamps")
        keep = ts.notna()
        df, ts = df[keep], ts[keep]

    if df.empty:
        return df, df

    order = ts.sort_values(kind="stable").index
    df, ts = df.loc[order], ts.loc[order]

    start = ts.iloc[0]
    test_end = start + pd.Timedelta(days=test_days)
    trim_end = start + pd.Timedelta(days=max_days)

    in_window = ts < trim_end
    test = df[in_window & (ts < test_end)]
    train = df[in_window & (ts >= test_end)]
    return train, test


def main() -> None:
    parser = argparse.ArgumentParser(description="Split datasets into training and testing CSVs.")
    parser.add_argument("-i", "--input", type=Path, default=INPUT_DIR, help="Input CSV directory")
    parser.add_argument("-o", "--output", type=Path, default=OUTPUT_DIR, help="Parent directory for trainingData and testingData")
    args = parser.parse_args()
    train_dir = args.output / "trainingData"
    test_dir = args.output / "testingData"
    train_dir.mkdir(parents=True, exist_ok=True)
    test_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(args.input.glob("*.csv"))
    if not files:
        print(f"No CSV files found in '{args.input}'.")
        return

    for path in files:
        print(path.name)
        try:
            df = pd.read_csv(path, sep=SEPARATOR)
            train, test = split_dataset(df)

            if train.empty:
                print(f"  warning: less than {TEST_DAYS} days of data, trainingData is empty")

            train.to_csv(train_dir / path.name, sep=SEPARATOR, index=False)
            test.to_csv(test_dir / path.name, sep=SEPARATOR, index=False)
            print(f"  train: {len(train)} rows, test: {len(test)} rows")
            
        except Exception as e:
            print(f"Failed to process file {path.name}. Error: {str(e)}")


if __name__ == "__main__":
    main()
