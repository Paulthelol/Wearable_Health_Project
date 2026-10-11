from pathlib import Path

import pandas as pd


# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("./datasets/initialData")
OUTPUT_DIR = Path("./datasets/processedData/segmentedData")
TARGET_COLUMN = "glucose"  
MAX_WINDOW_SIZE = 48      # Maximum number of rows per segment (e.g., 12 = 1 hour of 5-min intervals)
DELIMITER = ";"            
# ----------------------------------------------------------------------------


def assign_segments(df: pd.DataFrame, target_col: str, max_window_size: int) -> pd.DataFrame:
    """
    Adds a 'segment' column to the DataFrame indicating continuous sequences of data.
    - Rows with missing values (NaN/Null) in `target_col` are set to -1.
    - Continuous rows with values in `target_col` are assigned an incremental segment ID (1 to N).
    - If a segment exceeds `max_window_size`, it splits and starts a new segment ID.
    """
    segments = []
    current_segment_id = 1
    current_window_count = 0

    # Check every row of the target column for an empty value
    for value in df[target_col]:
        if pd.isna(value):
            segments.append(-1)
            # Increment segement id once after gap has been found
            if current_window_count > 0:
                current_segment_id += 1
                current_window_count = 0
        else:
            # Increment segment id after maximum window size has been reached
            if current_window_count >= max_window_size:
                current_segment_id += 1
                current_window_count = 0

            segments.append(current_segment_id)
            current_window_count += 1

    df["segment"] = segments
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
        df = assign_segments(df, TARGET_COLUMN, MAX_WINDOW_SIZE)

        # Save output file
        output_file_path = output_dir / file_path.name
        df.to_csv(output_file_path, sep=DELIMITER, index=False)
        print(f"  [Saved] -> {output_file_path}")

    print("\nProcessing complete!")


if __name__ == "__main__":
    process_directory(INPUT_DIR, OUTPUT_DIR)