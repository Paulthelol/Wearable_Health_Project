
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
]


# ---- Pipeline ---------------------------------------------------------------

def main():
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
                [sys.executable, str(script_path)],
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
