from pathlib import Path

import pandas as pd


# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("./datasets/processedData/cgm")
OUTPUT_DIR = Path("./datasets/processedData/segmentedData")
TARGET_COLUMN = "glucose"
RETURNED_COLUMNS = ["timestamp", "glucose", "segment"]
TIME_COLUMN = "timestamp"
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"  # Format for parsing datetime strings
MAX_GAP = "30min"    # Maximum amount of time (in minutes) allowed between consecutive rows in a segment
DELIMITER = ","            
# ----------------------------------------------------------------------------



def assign_segments(
    df: pd.DataFrame, 
    target_col: str, 
    max_gap: str, 
    time_col: str, 
    datetime_format: str, 
    returned_columns: list
) -> pd.DataFrame:
    """
    Adds a 'segment' column to the DataFrame indicating continuous sequences of data.
    - Rows with missing values (NaN/Null) in `target_col` are set to -1.
    - Continuous rows with values in `target_col` are assigned an incremental segment ID (1 to N).
    - If a segment exceeds `max_gap`, it splits and starts a new segment ID.
    """

    # Make a copy of the DataFrame to avoid modifying the original
    df = df.copy()
    gap_limit = pd.Timedelta(max_gap)
    if pd.isna(gap_limit) or gap_limit <= pd.Timedelta(0):
        raise ValueError("max_gap must be a positive duration string (e.g., '30min', '1h').")

    # Convert datetime column to pandas datetime format so we can calculate time differences
    df[time_col] = pd.to_datetime(df[time_col], format=datetime_format, errors="raise")

    if df[time_col].isna().any():
        raise ValueError("Missing or invalid datetime values found in the time column after conversion.")
    if df[time_col].duplicated().any():
        raise ValueError("Duplicate timestamps: review these before segmentation.")

    numeric_target = pd.to_numeric(df[target_col], errors="coerce")
    assert isinstance(numeric_target, pd.Series), "Conversion to numeric failed; check the target column."
    # Checks for invalid rows where the target column is not NaN but the numeric conversion failed
    invalid_rows = df[target_col].notna() & pd.isna(numeric_target)
    if invalid_rows.any() or numeric_target.isin([float("inf"), float("-inf")]).any():
        raise ValueError("Glucose must be a numeric value or genuinely missing for OG dataset.")
    df[target_col] = numeric_target

    # Sort the DataFrame by time to ensure proper segment assignment
    # Retains the original index for reference, but resets it after sorting
    df = df.sort_values(time_col).reset_index(drop=True)

    
    

    # True when glubose is present (not NaN), False when missing
    valid = df[target_col].notna()
    # Calculate the time difference between curent and previous timestamp
    elapsed = df[time_col].diff()
    # Shift the valid series for comparison with the previous row to determine if a new segment should start
    previous_valid = valid.shift(1, fill_value=False)

    segment_start = valid & (~previous_valid | (elapsed > gap_limit))

    df["segment"] = segment_start.cumsum().where(valid, -1)
    # Return only the specified columns
    df = pd.DataFrame(df[returned_columns])
    return df


def process_directory(input_dir: Path, output_dir: Path):
    """
    Processes all CSV files in `input_dir` and writes segmented results to `output_dir`.
    """
    # Ensure output directory exists
    output_dir.mkdir(parents=True, exist_ok=True)

    csv_files = list(input_dir.glob("*.csv"))
    if not csv_files:
        print(f"No CSV files found in '{input_dir}'.")
        return

    print(f"Found {len(csv_files)} file(s) to process.\n")

    for file_path in csv_files:
        print(f"Processing: {file_path.name}...")

        # Load CSV
        df = pd.read_csv(file_path, sep=DELIMITER)

        # Check if target column exists
        if TARGET_COLUMN not in df.columns:
            print(
                f"  [Skipped] Target column '{TARGET_COLUMN}' not found in {file_path.name}."
            )
            continue

        # Add segment column
        df = assign_segments(df, TARGET_COLUMN, MAX_GAP, TIME_COLUMN, DATETIME_FORMAT, RETURNED_COLUMNS)

        # Save output file
        output_file_path = output_dir / file_path.name
        df.to_csv(output_file_path, sep=DELIMITER, index=False)
        print(f"  [Saved] -> {output_file_path}")

    print("\nProcessing complete!")


if __name__ == "__main__":
    process_directory(INPUT_DIR, OUTPUT_DIR)