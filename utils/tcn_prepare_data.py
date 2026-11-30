from __future__ import annotations

import argparse
import importlib.util
import random
import re
from pathlib import Path

import numpy as np
import pandas as pd


DEFAULT_PATIENTS = {23, 11, 24, 21, 22, 18, 2, 15}


def _load_segment_datasets_module(repo_root: Path):
    module_path = repo_root / "utils" / "segment_datasets.py"
    if not module_path.exists():
        raise FileNotFoundError(f"segment_datasets.py is missing at {module_path}")

    spec = importlib.util.spec_from_file_location("segment_datasets", module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load segment_datasets.py from {module_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ensure_segmented_data(repo_root: Path, aligned_data_dir: Path | None = None) -> Path:
    """Segment aligned data if needed, then return the segmented directory."""
    aligned_dir = aligned_data_dir or repo_root / "datasets" / "processedData" / "alignedData"
    segmented_dir = repo_root / "datasets" / "processedData" / "segmentedData"
    segmented_dir.mkdir(parents=True, exist_ok=True)

    aligned_csvs = sorted(aligned_dir.glob("*.csv"))
    if aligned_csvs:
        segment_module = _load_segment_datasets_module(repo_root)
        segment_module.process_directory(aligned_dir, segmented_dir)
        return segmented_dir

    segmented_csvs = sorted(segmented_dir.glob("*_segmented.csv"))
    if not segmented_csvs:
        raise FileNotFoundError(
            "No segmented data was found. Create or place aligned CSVs in "
            f"{aligned_dir}, or run segment_datasets.py on that directory first."
        )

    return segmented_dir


def find_segmented_files(segmented_dir: Path) -> list[Path]:
    files = sorted(segmented_dir.glob("*_segmented.csv"))
    if not files:
        raise FileNotFoundError(f"No segmented CSV files were found in {segmented_dir}")
    return files


def select_patient_files(files: list[Path], patient_numbers: set[int]) -> list[tuple[int, Path]]:
    selected_files: list[tuple[int, Path]] = []
    found_patients: set[int] = set()

    for path in files:
        match = re.match(r"^HUPA([0-9]+)P_", path.name)
        if match is None:
            continue

        patient_number = int(match.group(1))
        if patient_number in patient_numbers:
            selected_files.append((patient_number, path))
            found_patients.add(patient_number)

    missing = patient_numbers - found_patients
    if missing:
        raise ValueError(f"Missing segmented files for patients: {sorted(missing)}")

    return selected_files


def load_selected_patients(selected_files: list[tuple[int, Path]]) -> pd.DataFrame:
    patient_tables: list[pd.DataFrame] = []
    for patient_number, path in selected_files:
        df = pd.read_csv(path)
        df["patient_id"] = f"{patient_number}P"
        df["source_file"] = path.name
        patient_tables.append(df)

    if not patient_tables:
        raise ValueError("No patient data was loaded from the selected files.")

    return pd.concat(patient_tables, ignore_index=True)


def normalize_time_and_glucose_columns(df: pd.DataFrame) -> pd.DataFrame:
    work = df.copy()

    if "timestamp" in work.columns:
        time_col = "timestamp"
    elif "time" in work.columns:
        time_col = "time"
    else:
        raise ValueError(f"Expected a time column named 'timestamp' or 'time'; found {list(work.columns)}")

    glucose_col = "glucose"
    if glucose_col not in work.columns:
        glucose_candidates = [c for c in work.columns if "glucose" in c.lower()]
        if not glucose_candidates:
            raise ValueError(f"Could not find a glucose column in {list(work.columns)}")
        glucose_col = glucose_candidates[0]

    work = work.rename(columns={time_col: "timestamp", glucose_col: "glucose"})
    work["timestamp"] = pd.to_datetime(work["timestamp"], errors="coerce")
    work["glucose"] = pd.to_numeric(work["glucose"], errors="coerce")
    return work


def prepare_time_series_frame(df: pd.DataFrame) -> pd.DataFrame:
    work = normalize_time_and_glucose_columns(df)
    work = work.dropna(subset=["timestamp", "glucose"]).copy()
    work = work.sort_values(["patient_id", "timestamp"]).reset_index(drop=True)

    if "segment" not in work.columns:
        work["segment"] = 0
    else:
        work["segment"] = pd.to_numeric(work["segment"], errors="coerce")
        work = work.dropna(subset=["segment"]).copy()

    duplicate_mask = work.duplicated(subset=["patient_id", "timestamp"], keep=False)
    if duplicate_mask.any():
        raise ValueError(f"Duplicate patient timestamps found: {duplicate_mask.sum()} rows")

    return work


def build_tcn_windows(
    df: pd.DataFrame,
    history_length: int = 12,
    forecast_steps: int = 6,
) -> tuple[np.ndarray, np.ndarray, list[tuple[str, int]]]:
    if history_length <= 0 or forecast_steps <= 0:
        raise ValueError("history_length and forecast_steps must be positive integers.")

    X_list: list[np.ndarray] = []
    y_list: list[float] = []
    meta: list[tuple[str, int]] = []

    for (patient_id, segment_id), group in df.groupby(["patient_id", "segment"], sort=False):
        group = group.sort_values("timestamp").reset_index(drop=True)
        glucose = group["glucose"].to_numpy(dtype=float)

        if len(glucose) < history_length + forecast_steps:
            continue

        for start_idx in range(len(glucose) - history_length - forecast_steps + 1):
            x_window = glucose[start_idx : start_idx + history_length]
            y_target = glucose[start_idx + history_length + forecast_steps - 1]
            X_list.append(x_window)
            y_list.append(float(y_target))
            meta.append((patient_id, int(segment_id)))

    if not X_list:
        raise ValueError(
            "No TCN samples were created. Check that the data has enough rows per patient segment and that the alignment/segmentation step succeeded."
        )

    X = np.asarray(X_list, dtype=np.float32)
    y = np.asarray(y_list, dtype=np.float32)
    return X, y, meta


def patient_split_for_tcn(
    patient_ids: list[str],
    validation_patient: str | None = None,
    test_patient: str | None = None,
) -> tuple[list[str], list[str], list[str]]:
    if validation_patient is not None or test_patient is not None:
        if validation_patient is None or test_patient is None:
            raise ValueError("Both validation and test patients must be specified together.")
        if validation_patient == test_patient:
            raise ValueError("Validation and test patients must be different.")
        unavailable = {validation_patient, test_patient} - set(patient_ids)
        if unavailable:
            raise ValueError(f"Validation/test patients have no usable data: {sorted(unavailable)}")
        held_out = {validation_patient, test_patient}
        train_ids = [patient_id for patient_id in sorted(patient_ids) if patient_id not in held_out]
        return train_ids, [validation_patient], [test_patient]

    # Match the XGBoost notebook split exactly: sorted IDs shuffled with
    # random.Random(42), first n-2 train, then 1 validation, then 1 test.
    patient_ids = sorted(patient_ids)
    shuffled = patient_ids.copy()
    random.Random(42).shuffle(shuffled)

    n_total = len(shuffled)
    n_train = n_total - 2
    train_ids = shuffled[:n_train]
    validation_ids = [shuffled[n_train]]
    test_ids = [shuffled[n_train + 1]]
    return train_ids, validation_ids, test_ids


def build_dataset(
    repo_root: Path,
    patient_numbers: set[int] | None = None,
    history_length: int = 12,
    forecast_steps: int = 6,
    aligned_data_dir: Path | None = None,
):
    patient_numbers = patient_numbers or DEFAULT_PATIENTS
    segmented_dir = ensure_segmented_data(repo_root, aligned_data_dir=aligned_data_dir)
    files = find_segmented_files(segmented_dir)
    selected_files = select_patient_files(files, patient_numbers)
    combined = load_selected_patients(selected_files)
    prepared = prepare_time_series_frame(combined)

    X, y, meta = build_tcn_windows(prepared, history_length=history_length, forecast_steps=forecast_steps)

    patient_ids = sorted(prepared["patient_id"].unique().tolist())
    train_patients, validation_patients, test_patients = patient_split_for_tcn(patient_ids)

    train_mask = np.array([meta_i[0] in set(train_patients) for meta_i in meta], dtype=bool)
    validation_mask = np.array([meta_i[0] in set(validation_patients) for meta_i in meta], dtype=bool)
    test_mask = np.array([meta_i[0] in set(test_patients) for meta_i in meta], dtype=bool)

    return {
        "X": X,
        "y": y,
        "meta": meta,
        "train_patients": train_patients,
        "validation_patients": validation_patients,
        "test_patients": test_patients,
        "train_mask": train_mask,
        "validation_mask": validation_mask,
        "test_mask": test_mask,
        "history_length": history_length,
        "forecast_steps": forecast_steps,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Prepare data for a TCN model using aligned/segmented patient glucose files. "
            "It will segment alignedData automatically if present, then convert each continuous patient segment "
            "into time-windowed training samples."
        )
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--patients", type=str, default="23,11,24,21,22,18,2,15")
    parser.add_argument("--history-length", type=int, default=12)
    parser.add_argument("--forecast-steps", type=int, default=6)
    parser.add_argument("--aligned-data-dir", type=Path, default=None)
    args = parser.parse_args()

    patient_numbers = {int(p.strip()) for p in args.patients.split(",") if p.strip()}
    dataset = build_dataset(
        repo_root=args.repo_root,
        patient_numbers=patient_numbers,
        history_length=args.history_length,
        forecast_steps=args.forecast_steps,
        aligned_data_dir=args.aligned_data_dir,
    )

    print("Training patients:", dataset["train_patients"])
    print("Validation patients:", dataset["validation_patients"])
    print("Test patients:", dataset["test_patients"])
    print("Total TCN samples:", len(dataset["y"]))
    print("Train samples:", int(dataset["train_mask"].sum()))
    print("Validation samples:", int(dataset["validation_mask"].sum()))
    print("Test samples:", int(dataset["test_mask"].sum()))
    print("Input shape:", dataset["X"].shape)
    print("Target shape:", dataset["y"].shape)

    if len(dataset["X"]) > 0:
        sample_index = 0
        print("\nExample sample:")
        print("Patient:", dataset["meta"][sample_index][0])
        print("Segment:", dataset["meta"][sample_index][1])
        print("Input window:", dataset["X"][sample_index].tolist())
        print("Target:", dataset["y"][sample_index])


if __name__ == "__main__":
    main()
