"""Split aligned time-series datasets into pastData and newData.

Uses alignedData (not segmentedData) because it keeps the insulin, carb and
other columns the flagger needs.

For each CSV in datasets/processedData/alignedData:
  1. Sort rows by time and trim the dataset to at most MAX_DAYS from its first
     timestamp.
  2. Put the final NEW_HOURS of the retained data in newData (the demo's
     "live" data).
  3. Put any earlier retained rows in pastData (the history the API loads).

Output files keep the original file name and use the same delimiter and columns.
"""

import argparse
from pathlib import Path

import pandas as pd

# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("datasets/processedData/alignedData")
OUTPUT_DIR = Path("datasets/processedData")
SEPARATOR = ","
TIMESTAMP_COLUMN = "timestamp"
MAX_DAYS = 14
NEW_HOURS = 24
# ----------------------------------------------------------------------------


def split_dataset(
    df: pd.DataFrame,
    timestamp_column: str = TIMESTAMP_COLUMN,
    max_days: int = MAX_DAYS,
    new_hours: int = NEW_HOURS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (past, new), keeping at most max_days from the first timestamp.
    new is the final new_hours of that window; past is everything before it."""
    if timestamp_column not in df.columns:
        raise KeyError(
            f"Column '{timestamp_column}' not found. Columns: {list(df.columns)}"
        )
    if max_days <= 0 or new_hours <= 0:
        raise ValueError("max_days and new_hours must be positive.")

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
    trim_end = start + pd.Timedelta(days=max_days)
    in_window = ts < trim_end
    df, ts = df[in_window], ts[in_window]

    if df.empty:
        return df, df

    new_start = ts.iloc[-1] - pd.Timedelta(hours=new_hours)
    past = df[ts < new_start]
    new = df[ts >= new_start]
    return past, new


def main() -> None:
    parser = argparse.ArgumentParser(description="Split aligned datasets into pastData and newData.")
    parser.add_argument("-i", "--input", type=Path, default=INPUT_DIR, help="Aligned CSV directory")
    parser.add_argument("-o", "--output", type=Path, default=OUTPUT_DIR,
                        help="Parent directory for pastData and newData")
    args = parser.parse_args()

    past_dir = args.output / "pastData"
    new_dir = args.output / "newData"
    past_dir.mkdir(parents=True, exist_ok=True)
    new_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(args.input.glob("*.csv"))
    if not files:
        print(f"No CSV files found in '{args.input}'.")
        return

    for path in files:
        print(path.name)
        try:
            df = pd.read_csv(path, sep=SEPARATOR)
            past, new = split_dataset(df)

            if past.empty:
                print(f"  warning: no pastData rows remain before the final {NEW_HOURS} hours")

            past.to_csv(past_dir / path.name, sep=SEPARATOR, index=False)
            new.to_csv(new_dir / path.name, sep=SEPARATOR, index=False)
            print(f"  past: {len(past)} rows, new: {len(new)} rows")
        except Exception as e:
            print(f"Failed to process file {path.name}. Error: {str(e)}")


if __name__ == "__main__":
    main()
