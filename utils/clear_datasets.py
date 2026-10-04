from pathlib import Path

TARGET_DIR = Path("datasets/processedData")


def main(directory):
    files = list(directory.rglob("*.csv"))

    if not files:
        print("No files found.")
        return

    print("The following files will be deleted:")
    for path in files:
        print(f"  {path}")

    confirm = input("\nContinue? (y/n): ").strip().lower()

    if confirm != "y":
        return

    for path in files:
        path.unlink()

    print(f"\nDeleted {len(files)} file(s) from {directory}.")


if __name__ == "__main__":
    main(TARGET_DIR)