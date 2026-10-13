"""Remove generated CSV datasets and CSV/TXT reports after confirmation."""

from pathlib import Path

# clean.py lives in utils/, alongside the project's datasets/ directory.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = PROJECT_ROOT / "datasets" / "processedData"
REPORTS_DIR = PROJECT_ROOT / "datasets" / "reports"


def find_files() -> list[Path]:
    """Find generated files without touching the original raw datasets."""
    files = []
    for directory, extensions in (
        (PROCESSED_DIR, {".csv"}),
        (REPORTS_DIR, {".csv", ".txt"}),
    ):
        if directory.is_dir():
            files.extend(
                path for path in directory.rglob("*")
                if path.is_file() and path.suffix.lower() in extensions
            )
    return sorted(set(files))


def main() -> None:
    """Show matching files and delete them only after explicit confirmation."""
    files = find_files()
    if not files:
        print("No matching files found.")
        return

    print("The following files will be deleted:")
    for path in files:
        print(f"  {path.relative_to(PROJECT_ROOT)}")

    confirmation = input(f"\nDelete these {len(files)} file(s)? (y/n): ").strip().lower()
    if confirmation != "y":
        print("Cancelled. No files were deleted.")
        return

    deleted = 0
    for path in files:
        try:
            path.unlink()
            deleted += 1
        except OSError as exc:
            print(f"Could not delete {path}: {exc}")
    print(f"\nDeleted {deleted} of {len(files)} file(s).")


if __name__ == "__main__":
    main()
