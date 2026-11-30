from __future__ import annotations

import argparse
import io
import json
import pickle
import random
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from utils.tcn_prepare_data import DEFAULT_PATIENTS, patient_split_for_tcn
from utils.tcn_training import TCNModel, evaluate_predictions


SNAPSHOT_COMMIT = "300b9da3d27da7f7fe33878cdc3bdaa1ca8ee649"
SENSOR_COLUMNS = ["heart_rate", "steps", "calories"]
EVENT_COLUMNS = ["rapid_insulin", "long_insulin", "carbs_grams", "carbs_portions"]
VALUE_COLUMNS = ["glucose", *SENSOR_COLUMNS, *EVENT_COLUMNS]
MASK_COLUMNS = [f"{column}_recorded" for column in VALUE_COLUMNS[1:]]
CHANNELS = [*VALUE_COLUMNS, *MASK_COLUMNS]


def load_snapshots(repo_root: Path, patients: set[int]) -> dict[str, pd.DataFrame]:
    frames = {}
    for patient in sorted(patients):
        git_path = "/".join(
            ["datasets", "processedData", "alignedData", f"HUPA{patient:04d}P_cgm_fitbit_aligned.csv"]
        )
        result = subprocess.run(
            ["git", "-C", str(repo_root), "show", f"{SNAPSHOT_COMMIT}:{git_path}"],
            capture_output=True,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(
                f"Cannot read historical snapshot for patient {patient}: "
                f"{result.stderr.decode('utf-8', errors='replace').strip()}"
            )
        frames[f"{patient}P"] = pd.read_csv(io.BytesIO(result.stdout))
    return frames


def prepare_patient_frame(frame: pd.DataFrame) -> pd.DataFrame:
    required = ["timestamp", *VALUE_COLUMNS]
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError(f"Snapshot is missing required columns: {missing}")

    data = frame[required].copy()
    data["timestamp"] = pd.to_datetime(data["timestamp"], format="mixed", utc=True, errors="raise")
    if data["timestamp"].isna().any() or data["timestamp"].duplicated().any():
        raise ValueError("Snapshot contains missing or duplicate timestamps.")
    data = data.sort_values("timestamp").reset_index(drop=True)
    for column in VALUE_COLUMNS:
        raw = data[column]
        numeric = pd.to_numeric(raw, errors="coerce")
        if (raw.notna() & numeric.isna()).any() or np.isinf(numeric.to_numpy(dtype=float)).any():
            raise ValueError(f"Snapshot contains invalid numeric values in {column}.")
        data[column] = numeric
    if (data[EVENT_COLUMNS] < 0).any().any():
        raise ValueError("Snapshot contains negative insulin or carbohydrate event values.")

    glucose_indices = np.flatnonzero(data["glucose"].notna().to_numpy())
    rows = []
    previous_index = None
    previous_time = None
    segment = 0
    for index in glucose_indices:
        timestamp = data.at[index, "timestamp"]
        new_segment = previous_time is None or timestamp - previous_time > pd.Timedelta(minutes=30)
        if new_segment:
            segment += 1
        start = index if new_segment else previous_index + 1
        row = {"timestamp": timestamp, "segment": segment, "glucose": data.at[index, "glucose"]}
        for column in SENSOR_COLUMNS:
            value = data.at[index, column]
            row[column] = value
            row[f"{column}_recorded"] = float(pd.notna(value))
        for column in EVENT_COLUMNS:
            events = data.loc[start:index, column].dropna()
            row[column] = float(events.sum()) if not events.empty else 0.0
            row[f"{column}_recorded"] = float(not events.empty)
        rows.append(row)
        previous_index, previous_time = index, timestamp

    if not rows:
        raise ValueError("Snapshot has no valid glucose readings.")
    return pd.DataFrame(rows)


def build_windows(
    frames: dict[str, pd.DataFrame],
    history_length: int = 12,
    horizon_minutes: int = 30,
    tolerance_minutes: int = 2,
    missing_target: Literal["skip", "persistence"] = "skip",
    validation_patient: str | None = None,
    test_patient: str | None = None,
) -> dict:
    if history_length <= 0 or horizon_minutes <= 0 or tolerance_minutes < 0:
        raise ValueError("History and horizon must be positive; tolerance cannot be negative.")
    if missing_target not in ("skip", "persistence"):
        raise ValueError("Missing target policy must be 'skip' or 'persistence'.")
    train_ids, validation_ids, test_ids = patient_split_for_tcn(
        list(frames),
        validation_patient=validation_patient,
        test_patient=test_patient,
    )
    X, y, patients, observed_target = [], [], [], []
    skipped = {patient: 0 for patient in frames}
    horizon = pd.Timedelta(minutes=horizon_minutes).value
    tolerance = pd.Timedelta(minutes=tolerance_minutes).value

    for patient, frame in frames.items():
        prepared = prepare_patient_frame(frame)
        for _, group in prepared.groupby("segment", sort=False):
            timestamps = group["timestamp"].astype("int64").to_numpy()
            values = group[CHANNELS].to_numpy(dtype=np.float32)
            for end in range(history_length - 1, len(group)):
                target_time = timestamps[end] + horizon
                insertion = int(np.searchsorted(timestamps, target_time))
                candidates = [
                    index for index in (insertion - 1, insertion)
                    if end < index < len(group) and abs(int(timestamps[index]) - target_time) <= tolerance
                ]
                if not candidates:
                    if missing_target != "persistence" or patient not in train_ids:
                        skipped[patient] += 1
                        continue
                    target = end
                else:
                    target = min(candidates, key=lambda index: (abs(int(timestamps[index]) - target_time), timestamps[index]))
                X.append(values[end - history_length + 1:end + 1])
                y.append(values[target, 0])
                patients.append(patient)
                observed_target.append(bool(candidates))

    if not X:
        raise ValueError("No windows have an observed target within the requested tolerance.")
    masks = {
        "train": np.array([patient in train_ids for patient in patients]),
        "validation": np.array([patient in validation_ids for patient in patients]),
        "test": np.array([patient in test_ids for patient in patients]),
    }
    if any(not mask.any() for mask in masks.values()):
        raise ValueError("Each patient split must have at least one observed-target window.")
    return {
        "X": np.asarray(X, dtype=np.float32),
        "y": np.asarray(y, dtype=np.float32),
        "masks": masks,
        "patients": {"train": train_ids, "validation": validation_ids, "test": test_ids},
        "skipped": skipped,
        "observed_target": np.asarray(observed_target, dtype=bool),
    }


def scale_windows(X: np.ndarray, train_mask: np.ndarray) -> tuple[np.ndarray, dict]:
    values = X[:, :, :len(VALUE_COLUMNS)].copy()
    train_values = values[train_mask].reshape(-1, len(VALUE_COLUMNS))
    fills = {}
    for column in SENSOR_COLUMNS:
        index = VALUE_COLUMNS.index(column)
        observed = train_values[:, index]
        observed = observed[np.isfinite(observed)]
        if not len(observed):
            raise ValueError(f"No training observations are available for {column}.")
        fills[column] = float(np.median(observed))
        values[:, :, index] = np.where(np.isnan(values[:, :, index]), fills[column], values[:, :, index])
    if not np.isfinite(values).all():
        raise ValueError("Non-finite model input remains after filling sensor values.")
    scaler = StandardScaler()
    scaler.fit(values[train_mask].reshape(-1, len(VALUE_COLUMNS)))
    scaled = scaler.transform(values.reshape(-1, len(VALUE_COLUMNS))).reshape(values.shape)
    return np.concatenate([scaled, X[:, :, len(VALUE_COLUMNS):]], axis=2).astype(np.float32), {
        "scaler": scaler,
        "sensor_fill": fills,
        "value_columns": VALUE_COLUMNS,
        "channels": CHANNELS,
    }


def train_model(
    X: np.ndarray, y: np.ndarray, masks: dict, epochs: int, batch_size: int, patience: int, seed: int
) -> TCNModel:
    torch.manual_seed(seed)
    model = TCNModel(history_length=X.shape[1], n_features=X.shape[2])
    optimizer = torch.optim.Adam(model.parameters())
    loss_fn = nn.MSELoss()
    loader = DataLoader(
        TensorDataset(torch.from_numpy(X[masks["train"]]), torch.from_numpy(y[masks["train"], None])),
        batch_size=batch_size,
        shuffle=True,
    )
    validation_X = torch.from_numpy(X[masks["validation"]])
    validation_y = torch.from_numpy(y[masks["validation"], None])
    best_loss = float("inf")
    best_state = None
    stale = 0
    for epoch in range(1, epochs + 1):
        model.train()
        losses = []
        for batch_X, batch_y in loader:
            optimizer.zero_grad()
            loss = loss_fn(model(batch_X), batch_y)
            loss.backward()
            optimizer.step()
            losses.append(loss.item())
        model.eval()
        with torch.no_grad():
            validation_loss = loss_fn(model(validation_X), validation_y).item()
        if not np.isfinite(validation_loss):
            raise RuntimeError("Training produced a non-finite validation loss.")
        print(f"Epoch {epoch:03d}: train MSE {np.mean(losses):.3f}, validation MSE {validation_loss:.3f}")
        if validation_loss < best_loss - 1e-6:
            best_loss = validation_loss
            best_state = {key: value.detach().clone() for key, value in model.state_dict().items()}
            stale = 0
        else:
            stale += 1
        if stale >= patience:
            break
    if best_state is None:
        raise RuntimeError("Training did not produce a valid model.")
    model.load_state_dict(best_state)
    model.eval()
    return model


def score_model(model: TCNModel, X: np.ndarray, y: np.ndarray, mask: np.ndarray) -> dict:
    with torch.no_grad():
        prediction = model(torch.from_numpy(X[mask])).squeeze(1).numpy()
    mae, rmse = evaluate_predictions(y[mask], prediction)
    return {"MAE": mae, "RMSE": rmse, "observed_samples": int(mask.sum())}


def main() -> None:
    parser = argparse.ArgumentParser(description="Train multimodal and glucose-only TCNs.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--patients", default=",".join(str(patient) for patient in sorted(DEFAULT_PATIENTS)))
    parser.add_argument("--validation-patient", default=None, help="Patient ID to reserve for validation.")
    parser.add_argument("--test-patient", default=None, help="Patient ID to reserve for testing.")
    parser.add_argument("--history-length", type=int, default=12)
    parser.add_argument("--horizon-minutes", type=int, default=30)
    parser.add_argument("--tolerance-minutes", type=int, default=2)
    parser.add_argument("--missing-target", choices=("skip", "persistence"), default="skip")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--patience", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-dir", type=Path, default=Path("models"))
    args = parser.parse_args()
    if min(args.epochs, args.batch_size, args.patience) <= 0:
        parser.error("epochs, batch-size, and patience must be positive")
    patient_numbers = {int(value.strip()) for value in args.patients.split(",") if value.strip()}
    if len(patient_numbers) < 3 or min(patient_numbers) <= 0:
        parser.error("at least three positive patient numbers are required")

    repo_root = args.repo_root.resolve()
    output_dir = args.output_dir if args.output_dir.is_absolute() else repo_root / args.output_dir
    if args.missing_target == "persistence":
        model_name = "tcn_model_multimodal_persistence_fallback"
        baseline_name = "tcn_model_glucose_persistence_fallback"
    else:
        model_name = "tcn_model_multimodal"
        baseline_name = "tcn_model_observed_glucose"
    model_path = output_dir / f"{model_name}.pt"
    baseline_path = output_dir / f"{baseline_name}.pt"
    scaler_path = output_dir / f"{model_name}_scaler.pkl"
    config_path = output_dir / f"{model_name}_config.json"
    for path in (model_path, baseline_path, scaler_path, config_path):
        if path.exists():
            raise FileExistsError(f"Refusing to overwrite existing artifact: {path}")

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.set_num_threads(1)
    frames = load_snapshots(repo_root, patient_numbers)
    dataset = build_windows(
        frames,
        args.history_length,
        args.horizon_minutes,
        args.tolerance_minutes,
        args.missing_target,
        validation_patient=args.validation_patient,
        test_patient=args.test_patient,
    )
    X, preprocessing = scale_windows(dataset["X"], dataset["masks"]["train"])
    glucose_X = X[:, :, :1].copy()
    y = dataset["y"]
    masks = dataset["masks"]
    observed = dataset["observed_target"]
    for split in masks:
        skipped = sum(dataset["skipped"][patient] for patient in dataset["patients"][split])
        observed_count = int((masks[split] & observed).sum())
        fallback_count = int((masks[split] & ~observed).sum())
        print(f"{split}: {observed_count} observed-target windows; {fallback_count} fallback; {skipped} skipped")

    print("\nTraining multimodal TCN")
    model = train_model(X, y, masks, args.epochs, args.batch_size, args.patience, args.seed)
    print("\nTraining glucose-only TCN")
    baseline = train_model(glucose_X, y, masks, args.epochs, args.batch_size, args.patience, args.seed)
    metrics = {}
    for split in ("validation", "test"):
        mask = masks[split]
        persistence_mae, persistence_rmse = evaluate_predictions(y[mask], dataset["X"][mask, -1, 0])
        metrics[split] = {
            "multimodal": score_model(model, X, y, mask),
            "glucose_only": score_model(baseline, glucose_X, y, mask),
            "persistence": {"MAE": persistence_mae, "RMSE": persistence_rmse, "observed_samples": int(mask.sum())},
        }
    print("\nComparison on identical observed-target windows:")
    print(json.dumps(metrics, indent=2))

    output_dir.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), model_path)
    torch.save(baseline.state_dict(), baseline_path)
    with scaler_path.open("wb") as file:
        pickle.dump(preprocessing, file)
    config = {
        "snapshot_commit": SNAPSHOT_COMMIT,
        "target_definition": f"Nearest observed same-segment glucose at {args.horizon_minutes} minutes, "
        f"within +/-{args.tolerance_minutes} minutes; otherwise "
        + ("use the last input glucose for training, and skip validation/test windows."
           if args.missing_target == "persistence" else "skip the window."),
        "missing_target": args.missing_target,
        "history_length": args.history_length,
        "channels": CHANNELS,
        "n_features": len(CHANNELS),
        "event_handling": "Sum recorded events since previous glucose reading within the segment; "
        "use zero plus a recorded mask when absent.",
        "sensor_handling": "Training-set median plus recorded mask; scaler fitted on training windows only.",
        "patients": dataset["patients"],
        "observed_windows": {split: int((mask & observed).sum()) for split, mask in masks.items()},
        "fallback_windows": {split: int((mask & ~observed).sum()) for split, mask in masks.items()},
        "skipped_windows": {
            split: sum(dataset["skipped"][patient] for patient in dataset["patients"][split])
            for split in masks
        },
        "epochs_limit": args.epochs,
        "batch_size": args.batch_size,
        "patience": args.patience,
        "seed": args.seed,
        "framework": f"torch {torch.__version__}",
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "metrics": metrics,
    }
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved model, glucose-only comparison, scaler, and config in {output_dir}")


if __name__ == "__main__":
    main()
