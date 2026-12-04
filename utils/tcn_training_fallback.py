from __future__ import annotations

import argparse
import json
import pickle
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from utils.tcn_prepare_data import (
    DEFAULT_PATIENTS,
    ensure_segmented_data,
    find_segmented_files,
    load_selected_patients,
    patient_split_for_tcn,
    prepare_time_series_frame,
    select_patient_files,
)
from utils.tcn_training import TCNModel, evaluate_predictions


def build_30_minute_windows_with_fallback(
    df: pd.DataFrame,
    history_length: int = 12,
    horizon_minutes: int = 30,
    tolerance_minutes: int = 2,
) -> tuple[np.ndarray, np.ndarray, list[tuple[str, int]], np.ndarray]:
    if history_length <= 0 or horizon_minutes <= 0 or tolerance_minutes < 0:
        raise ValueError("history_length and horizon_minutes must be positive; tolerance cannot be negative.")

    X_list: list[np.ndarray] = []
    y_list: list[float] = []
    meta: list[tuple[str, int]] = []
    observed_target: list[bool] = []
    horizon_ns = pd.Timedelta(minutes=horizon_minutes).value
    tolerance_ns = pd.Timedelta(minutes=tolerance_minutes).value

    for (patient_id, segment_id), group in df.groupby(["patient_id", "segment"], sort=False):
        group = group.sort_values("timestamp").reset_index(drop=True)
        glucose = group["glucose"].to_numpy(dtype=np.float32)
        timestamps_ns = group["timestamp"].to_numpy(dtype="datetime64[ns]").astype(np.int64)

        if len(glucose) < history_length:
            continue

        for start_idx in range(len(glucose) - history_length + 1):
            end_idx = start_idx + history_length - 1
            x_window = glucose[start_idx : end_idx + 1]
            target_time_ns = timestamps_ns[end_idx] + horizon_ns
            insertion_idx = int(np.searchsorted(timestamps_ns, target_time_ns))
            candidates = {
                idx
                for idx in (insertion_idx - 1, insertion_idx)
                if end_idx < idx < len(glucose)
                and abs(int(timestamps_ns[idx]) - int(target_time_ns)) <= tolerance_ns
            }

            if candidates:
                target_idx = min(
                    candidates,
                    key=lambda idx: (
                        abs(int(timestamps_ns[idx]) - int(target_time_ns)),
                        int(timestamps_ns[idx]),
                    ),
                )
                target = float(glucose[target_idx])
                has_observed_target = True
            else:
                target = float(glucose[end_idx])
                has_observed_target = False

            X_list.append(x_window)
            y_list.append(target)
            meta.append((str(patient_id), int(segment_id)))
            observed_target.append(has_observed_target)

    if not X_list:
        raise ValueError(
            "No TCN windows were built. Check that selected segments contain at least "
            f"{history_length} valid glucose rows."
        )

    return (
        np.asarray(X_list, dtype=np.float32),
        np.asarray(y_list, dtype=np.float32),
        meta,
        np.asarray(observed_target, dtype=bool),
    )


def load_windows(
    repo_root: Path,
    patient_numbers: set[int],
    history_length: int,
    horizon_minutes: int,
    tolerance_minutes: int,
    aligned_data_dir: Path | None,
    validation_patient: str | None = None,
    test_patient: str | None = None,
):
    segmented_dir = ensure_segmented_data(repo_root, aligned_data_dir=aligned_data_dir)
    files = find_segmented_files(segmented_dir)
    selected_files = select_patient_files(files, patient_numbers)
    prepared = prepare_time_series_frame(load_selected_patients(selected_files))

    X, y, meta, observed_target = build_30_minute_windows_with_fallback(
        prepared,
        history_length=history_length,
        horizon_minutes=horizon_minutes,
        tolerance_minutes=tolerance_minutes,
    )
    patient_ids = sorted(prepared["patient_id"].unique().tolist())
    train_patients, validation_patients, test_patients = patient_split_for_tcn(
        patient_ids,
        validation_patient=validation_patient,
        test_patient=test_patient,
    )
    train_mask = np.array([item[0] in train_patients for item in meta], dtype=bool)
    validation_mask = np.array([item[0] in validation_patients for item in meta], dtype=bool)
    test_mask = np.array([item[0] in test_patients for item in meta], dtype=bool)

    return {
        "X": X,
        "y": y,
        "meta": meta,
        "observed_target": observed_target,
        "train_mask": train_mask,
        "validation_mask": validation_mask,
        "test_mask": test_mask,
        "train_patients": train_patients,
        "validation_patients": validation_patients,
        "test_patients": test_patients,
    }


def scale_windows(dataset: dict):
    X = dataset["X"]
    train_mask = dataset["train_mask"]
    scaler = StandardScaler()
    scaler.fit(X[train_mask].reshape(-1, 1))
    X_scaled = scaler.transform(X.reshape(-1, 1)).reshape(X.shape + (1,))
    return X_scaled.astype(np.float32), scaler


def evaluate_on_observed_targets(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    baseline: np.ndarray,
) -> dict[str, float]:
    model_mae, model_rmse = evaluate_predictions(y_true, y_pred)
    baseline_mae = mean_absolute_error(y_true, baseline)
    baseline_rmse = np.sqrt(mean_squared_error(y_true, baseline))
    return {
        "MAE": model_mae,
        "RMSE": model_rmse,
        "persistence_MAE": float(baseline_mae),
        "persistence_RMSE": float(baseline_rmse),
        "observed_samples": int(len(y_true)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Train a separate TCN using a 30-minute target; when no same-segment "
            "reading is within tolerance, use the window's last glucose value."
        )
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument(
        "--patients",
        type=str,
        default=",".join(str(patient) for patient in sorted(DEFAULT_PATIENTS)),
    )
    parser.add_argument(
        "--validation-patient",
        type=str,
        default=None,
        help="Patient ID to reserve for validation (for example, 11P).",
    )
    parser.add_argument(
        "--test-patient",
        type=str,
        default=None,
        help="Patient ID to reserve for testing (for example, 15P).",
    )
    parser.add_argument("--history-length", type=int, default=12)
    parser.add_argument("--horizon-minutes", type=int, default=30)
    parser.add_argument("--tolerance-minutes", type=int, default=2)
    parser.add_argument("--aligned-data-dir", type=Path, default=None)
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--patience", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--save-model",
        type=Path,
        default=Path("models/tcn_model_persistence_fallback.pt"),
        help="Separate artifact path; does not overwrite the original TCN model.",
    )
    parser.add_argument(
        "--current-model",
        type=Path,
        default=Path("models/tcn_model.pt"),
        help="Existing TCN model used for same-case comparison.",
    )
    parser.add_argument(
        "--current-scaler",
        type=Path,
        default=Path("models/tcn_model_scaler.pkl"),
        help="Scaler belonging to the existing TCN model.",
    )
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    repo_root = args.repo_root.resolve()
    model_path = args.save_model if args.save_model.is_absolute() else repo_root / args.save_model
    current_model_path = (
        args.current_model
        if args.current_model.is_absolute()
        else repo_root / args.current_model
    )
    current_scaler_path = (
        args.current_scaler
        if args.current_scaler.is_absolute()
        else repo_root / args.current_scaler
    )
    if not current_model_path.is_file() or not current_scaler_path.is_file():
        raise FileNotFoundError(
            "The existing TCN weights and scaler are required for same-case comparison: "
            f"{current_model_path}, {current_scaler_path}"
        )

    patient_numbers = {int(value.strip()) for value in args.patients.split(",") if value.strip()}
    dataset = load_windows(
        repo_root=repo_root,
        patient_numbers=patient_numbers,
        history_length=args.history_length,
        horizon_minutes=args.horizon_minutes,
        tolerance_minutes=args.tolerance_minutes,
        aligned_data_dir=args.aligned_data_dir,
        validation_patient=args.validation_patient,
        test_patient=args.test_patient,
    )
    X_scaled, scaler = scale_windows(dataset)
    X = dataset["X"]
    y = dataset["y"]
    observed = dataset["observed_target"]

    train_mask = dataset["train_mask"]
    validation_observed_mask = dataset["validation_mask"] & observed
    test_observed_mask = dataset["test_mask"] & observed
    if not validation_observed_mask.any():
        raise ValueError("Validation patient has no observed 30-minute targets for early stopping.")
    if not test_observed_mask.any():
        raise ValueError("Test patient has no observed 30-minute targets for final evaluation.")

    X_train = torch.from_numpy(X_scaled[train_mask])
    y_train = torch.from_numpy(y[train_mask, None])
    X_validation = torch.from_numpy(X_scaled[validation_observed_mask])
    y_validation = torch.from_numpy(y[validation_observed_mask, None])
    X_test_observed = torch.from_numpy(X_scaled[test_observed_mask])

    model = TCNModel(history_length=args.history_length, n_features=1)
    optimizer = torch.optim.Adam(model.parameters())
    loss_fn = nn.MSELoss()
    train_loader = DataLoader(
        TensorDataset(X_train, y_train),
        batch_size=args.batch_size,
        shuffle=True,
    )

    fallback_train_count = int((train_mask & ~observed).sum())
    print("Training patients:", dataset["train_patients"])
    print("Validation patients:", dataset["validation_patients"])
    print("Test patients:", dataset["test_patients"])
    print("Training windows:", len(X_train), f"(fallback labels: {fallback_train_count})")
    print(
        "Validation windows:",
        int(dataset["validation_mask"].sum()),
        f"(observed targets: {int(validation_observed_mask.sum())})",
    )
    print(
        "Test windows:",
        int(dataset["test_mask"].sum()),
        f"(observed targets: {int(test_observed_mask.sum())})",
    )

    best_val_loss = float("inf")
    best_state = None
    epochs_without_improvement = 0
    for epoch in range(1, args.epochs + 1):
        model.train()
        train_losses = []
        for batch_X, batch_y in train_loader:
            optimizer.zero_grad()
            loss = loss_fn(model(batch_X), batch_y)
            loss.backward()
            optimizer.step()
            train_losses.append(loss.item())

        model.eval()
        with torch.no_grad():
            val_loss = loss_fn(model(X_validation), y_validation).item()
            val_mae = (model(X_validation) - y_validation).abs().mean().item()

        if val_loss < best_val_loss - 1e-6:
            best_val_loss = val_loss
            best_state = {key: value.detach().clone() for key, value in model.state_dict().items()}
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1

        print(
            f"Epoch {epoch:03d} - loss: {np.mean(train_losses):.4f} "
            f"- val_observed_loss: {val_loss:.4f} - val_observed_mae: {val_mae:.4f}"
        )
        if epochs_without_improvement >= args.patience:
            print(f"Early stopping at epoch {epoch} (patience {args.patience})")
            break

    if best_state is None:
        raise RuntimeError("Training did not produce a best model state.")
    model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        fallback_model_validation = model(X_validation).squeeze(1).numpy()
        fallback_model_test = model(X_test_observed).squeeze(1).numpy()

    validation_true = y[validation_observed_mask]
    test_true = y[test_observed_mask]
    validation_baseline = X[validation_observed_mask, -1]
    test_baseline = X[test_observed_mask, -1]
    fallback_validation_metrics = evaluate_on_observed_targets(
        validation_true, fallback_model_validation, validation_baseline
    )
    fallback_test_metrics = evaluate_on_observed_targets(
        test_true, fallback_model_test, test_baseline
    )

    current_model = TCNModel(history_length=args.history_length, n_features=1)
    current_model.load_state_dict(torch.load(current_model_path, map_location="cpu", weights_only=True))
    current_model.eval()
    with open(current_scaler_path, "rb") as scaler_file:
        current_scaler: StandardScaler = pickle.load(scaler_file)
    X_current_scaled = current_scaler.transform(X.reshape(-1, 1)).reshape(X.shape + (1,))
    X_current_validation = torch.from_numpy(
        X_current_scaled[validation_observed_mask].astype(np.float32)
    )
    X_current_test = torch.from_numpy(X_current_scaled[test_observed_mask].astype(np.float32))
    with torch.no_grad():
        current_validation_predictions = current_model(X_current_validation).squeeze(1).numpy()
        current_test_predictions = current_model(X_current_test).squeeze(1).numpy()

    current_validation_metrics = evaluate_on_observed_targets(
        validation_true, current_validation_predictions, validation_baseline
    )
    current_test_metrics = evaluate_on_observed_targets(
        test_true, current_test_predictions, test_baseline
    )

    comparison = pd.DataFrame(
        [
            {
                "model": "Current TCN (6 rows ahead)",
                "validation_MAE": current_validation_metrics["MAE"],
                "validation_RMSE": current_validation_metrics["RMSE"],
                "test_MAE": current_test_metrics["MAE"],
                "test_RMSE": current_test_metrics["RMSE"],
            },
            {
                "model": "New TCN (30m + persistence fallback)",
                "validation_MAE": fallback_validation_metrics["MAE"],
                "validation_RMSE": fallback_validation_metrics["RMSE"],
                "test_MAE": fallback_test_metrics["MAE"],
                "test_RMSE": fallback_test_metrics["RMSE"],
            },
            {
                "model": "Persistence baseline",
                "validation_MAE": current_validation_metrics["persistence_MAE"],
                "validation_RMSE": current_validation_metrics["persistence_RMSE"],
                "test_MAE": current_test_metrics["persistence_MAE"],
                "test_RMSE": current_test_metrics["persistence_RMSE"],
            },
        ]
    )
    print("\nComparison on identical observed-target windows only:")
    print(comparison.to_string(index=False))

    model_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), model_path)
    scaler_path = model_path.with_name(model_path.stem + "_scaler.pkl")
    with open(scaler_path, "wb") as scaler_file:
        pickle.dump(scaler, scaler_file)
    config_path = model_path.with_name(model_path.stem + "_config.json")
    config = {
        "glucose_scaler": {"mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist()},
        "target_definition": (
            f"Reading nearest to {args.horizon_minutes} minutes after the last input "
            f"within +/-{args.tolerance_minutes} minutes; otherwise use last input glucose."
        ),
        "fallback_applies_to": "training labels when no same-segment target is in tolerance",
        "validation_and_test_scoring": "observed targets only",
        "history_length": args.history_length,
        "horizon_minutes": args.horizon_minutes,
        "tolerance_minutes": args.tolerance_minutes,
        "n_features": 1,
        "architecture": "3x CausalConv1d(32, kernel=3) -> Dense(32) -> Dense(1)",
        "framework": f"torch {torch.__version__}",
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "train_patients": dataset["train_patients"],
        "validation_patients": dataset["validation_patients"],
        "test_patients": dataset["test_patients"],
        "train_windows": int(train_mask.sum()),
        "train_fallback_labels": fallback_train_count,
        "validation_observed_targets": int(validation_observed_mask.sum()),
        "test_observed_targets": int(test_observed_mask.sum()),
        "metrics": {
            "validation": fallback_validation_metrics,
            "test": fallback_test_metrics,
            "current_tcn_validation": current_validation_metrics,
            "current_tcn_test": current_test_metrics,
        },
    }
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print("\nSaved separate model to:", model_path)
    print("Saved scaler to:", scaler_path)
    print("Saved config to:", config_path)


if __name__ == "__main__":
    main()
