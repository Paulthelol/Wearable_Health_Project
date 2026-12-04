import argparse
from pathlib import Path
import subprocess
import sys

# ---- Configuration ---------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent
SCRIPTS_DIR = PROJECT_ROOT / "utils"

PROCESSING_SCRIPTS = [
    "normalize_cgm.py",
    "normalize_fitbit.py",
    "align_datasets.py",
    "segment_datasets.py",
    "split_datasets_last_24_hrs.py",
]


# ---- Pipeline ---------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Run the data preprocessing pipeline.")
    parser.add_argument("-i", "--input", type=Path, default=Path("datasets/rawData"), help="Raw data directory")
    parser.add_argument("-o", "--output", type=Path, default=Path("datasets/processedData"), help="Parent directory for processed datasets")
    parser.add_argument("--reports", type=Path, default=Path("datasets/reports"), help="Parent directory for reports")
    args = parser.parse_args()
    script_arguments = {
        "normalize_cgm.py": [
            "--input", args.input, "--output", args.output / "cgm",
            "--reports", args.reports / "cgm",
        ],
        "normalize_fitbit.py": [
            "--input", args.input, "--output", args.output / "fitbit",
            "--reports", args.reports / "fitbit",
        ],
        "align_datasets.py": [
            "--cgm-input", args.output / "cgm", "--fitbit-input", args.output / "fitbit",
            "--output", args.output / "alignedData", "--reports", args.reports / "alignedData",
        ],
        "segment_datasets.py": [
            "--input", args.output / "alignedData", "--output", args.output / "segmentedData",
            "--reports", args.reports / "segmentedData",
        ],
        "split_datasets_last_24_hrs.py": [
            "--input", args.output / "alignedData", "--output", args.output,
        ],
    }

    print("=" * 70)
    print("STARTING DATA PROCESSING PIPELINE")
    print("=" * 70)

    for index, script_name in enumerate(PROCESSING_SCRIPTS, start=1):
        script_path = SCRIPTS_DIR / script_name

        if not script_path.is_file():
            print(f"\nERROR: Processing script not found: {script_path}")
            return 1

        print(f"\n[{index}/{len(PROCESSING_SCRIPTS)}] Running {script_name}")
        print("-" * 70)

        try:
            subprocess.run(
                [sys.executable, str(script_path), *map(str, script_arguments[script_name])],
                cwd=PROJECT_ROOT,
                check=True,
            )

        except subprocess.CalledProcessError as error:
            print(f"\nERROR: {script_name} failed.")
            print(f"Exit code: {error.returncode}")
            print("Pipeline stopped. Remaining scripts will not run.")
            return error.returncode or 1

        print(f"\nCompleted: {script_name}")

    print("\n" + "=" * 70)
    print("DATA PROCESSING PIPELINE COMPLETED SUCCESSFULLY")
    print("=" * 70)

    return 0


if __name__ == "__main__":
    sys.exit(main())
