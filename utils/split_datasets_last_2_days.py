"""Split segmented time-series datasets into pastData and newData.

For each CSV in datasets/processedData/segmentedData:
  1. Sort rows by time and trim the dataset to at most MAX_DAYS from its first
     timestamp.
  2. Put the final NEW_DAYS of the retained data in newData.
  3. Put any earlier retained rows in pastData.

Output files keep the original file name and use the same delimiter and columns.
"""

from pathlib import Path

import pandas as pd

# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("datasets/processedData/segmentedData")
OUTPUT_DIR = Path("datasets/processedData")
SEPARATOR = ","
TIMESTAMP_COLUMN = "timestamp"
MAX_DAYS = 14
NEW_DAYS = 2
# ----------------------------------------------------------------------------


def split_dataset(
    df: pd.DataFrame,
    timestamp_column: str = TIMESTAMP_COLUMN,
    max_days: int = MAX_DAYS,
    new_days: int = NEW_DAYS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (past, new), keeping at most max_days from the first timestamp."""
    if timestamp_column not in df.columns:
        raise KeyError(
            f"Column '{timestamp_column}' not found. Columns: {list(df.columns)}"
        )
    if max_days <= 0 or new_days <= 0:
        raise ValueError("max_days and new_days must be positive.")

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

    new_start = ts.iloc[-1] - pd.Timedelta(days=new_days)
    past = df[ts < new_start]
    new = df[ts >= new_start]
    return past, new


def main() -> None:
    past_dir = OUTPUT_DIR / "pastData"
    new_dir = OUTPUT_DIR / "newData"
    past_dir.mkdir(parents=True, exist_ok=True)
    new_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(INPUT_DIR.glob("*.csv"))
    if not files:
        print(f"No CSV files found in '{INPUT_DIR}'.")
        return

    for path in files:
        print(path.name)
        try:
            df = pd.read_csv(path, sep=SEPARATOR)
            past, new = split_dataset(df)

            if past.empty:
                print("  warning: no pastData rows remain before the final 2 days")

            past.to_csv(past_dir / path.name, sep=SEPARATOR, index=False)
            new.to_csv(new_dir / path.name, sep=SEPARATOR, index=False)
            print(f"  past: {len(past)} rows, new: {len(new)} rows")
        except Exception as e:
            print(f"Failed to process file {path.name}. Error: {str(e)}")


if __name__ == "__main__":
    main()
