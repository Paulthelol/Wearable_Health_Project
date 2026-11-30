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
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.preprocessing import StandardScaler

try:
    import torch
    from torch import nn
    from torch.utils.data import DataLoader, TensorDataset
except ImportError as exc:  # pragma: no cover - runtime environment check
    raise RuntimeError(
        "PyTorch is required for the TCN model. Install it with: "
        "python -m pip install torch --index-url https://download.pytorch.org/whl/cpu"
    ) from exc

from utils.tcn_prepare_data import build_dataset


class CausalConv1d(nn.Module):
    """Conv1d with left-only (causal) padding so outputs never see the future."""

    def __init__(self, in_channels: int, out_channels: int, kernel_size: int):
        super().__init__()
        self.left_pad = kernel_size - 1
        self.conv = nn.Conv1d(in_channels, out_channels, kernel_size)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = nn.functional.pad(x, (self.left_pad, 0))
        return self.conv(x)


class TCNModel(nn.Module):
    """Same architecture as the original Keras version: 3 causal conv layers
    (32 filters, kernel 3, ReLU), then flatten -> dense 32 -> dense 1."""

    def __init__(self, history_length: int, n_features: int):
        super().__init__()
        self.conv1 = CausalConv1d(n_features, 32, kernel_size=3)
        self.conv2 = CausalConv1d(32, 32, kernel_size=3)
        self.conv3 = CausalConv1d(32, 32, kernel_size=3)
        self.fc1 = nn.Linear(32 * history_length, 32)
        self.fc2 = nn.Linear(32, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (batch, history_length, n_features) -> conv expects (batch, channels, length)
        x = x.transpose(1, 2)
        x = torch.relu(self.conv1(x))
        x = torch.relu(self.conv2(x))
        x = torch.relu(self.conv3(x))
        x = x.flatten(start_dim=1)
        x = torch.relu(self.fc1(x))
        return self.fc2(x)


def make_split_masks(dataset: dict, train_patients: list[str], validation_patients: list[str], test_patients: list[str]):
    meta = dataset["meta"]
    train_mask = np.array([m[0] in set(train_patients) for m in meta], dtype=bool)
    val_mask = np.array([m[0] in set(validation_patients) for m in meta], dtype=bool)
    test_mask = np.array([m[0] in set(test_patients) for m in meta], dtype=bool)
    return train_mask, val_mask, test_mask


def prepare_training_data(dataset: dict):
    X = dataset["X"].astype(np.float32)
    y = dataset["y"].astype(np.float32)

    X_3d = X[:, :, None]

    train_mask = dataset["train_mask"]
    val_mask = dataset["validation_mask"]
    test_mask = dataset["test_mask"]

    X_train = X_3d[train_mask]
    y_train = y[train_mask]

    X_val = X_3d[val_mask]
    y_val = y[val_mask]

    X_test = X_3d[test_mask]
    y_test = y[test_mask]

    baseline_val = X[val_mask, -1]
    baseline_test = X[test_mask, -1]

    scaler = StandardScaler()
    scaler.fit(X_train.reshape(-1, 1))

    X_train_scaled = scaler.transform(X_train.reshape(-1, 1)).reshape(X_train.shape)
    X_val_scaled = scaler.transform(X_val.reshape(-1, 1)).reshape(X_val.shape)
    X_test_scaled = scaler.transform(X_test.reshape(-1, 1)).reshape(X_test.shape)

    return {
        "X_train": X_train_scaled,
        "y_train": y_train,
        "X_val": X_val_scaled,
        "y_val": y_val,
        "X_test": X_test_scaled,
        "y_test": y_test,
        "baseline_val": baseline_val,
        "baseline_test": baseline_test,
        "train_patients": dataset["train_patients"],
        "validation_patients": dataset["validation_patients"],
        "test_patients": dataset["test_patients"],
        "scaler": scaler,
    }


def evaluate_predictions(y_true: np.ndarray, y_pred: np.ndarray) -> tuple[float, float]:
    mae = mean_absolute_error(y_true, y_pred)
    rmse = np.sqrt(mean_squared_error(y_true, y_pred))
    return float(mae), float(rmse)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train and evaluate a simple TCN model (PyTorch) on patient-segmented glucose windows."
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--patients", type=str, default="23,11,24,21,22,18,2,15")
    parser.add_argument("--history-length", type=int, default=12)
    parser.add_argument("--forecast-steps", type=int, default=6)
    parser.add_argument("--aligned-data-dir", type=Path, default=None)
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--patience", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--save-model",
        type=Path,
        default=None,
        help="Path to save the trained model weights, e.g. models/tcn_model.pt",
    )
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    patient_numbers = {int(p.strip()) for p in args.patients.split(",") if p.strip()}
    dataset = build_dataset(
        repo_root=args.repo_root,
        patient_numbers=patient_numbers,
        history_length=args.history_length,
        forecast_steps=args.forecast_steps,
        aligned_data_dir=args.aligned_data_dir,
    )

    prep = prepare_training_data(dataset)

    X_train = torch.from_numpy(prep["X_train"])
    y_train = torch.from_numpy(prep["y_train"]).unsqueeze(1)
    X_val = torch.from_numpy(prep["X_val"])
    y_val = torch.from_numpy(prep["y_val"]).unsqueeze(1)
    X_test = torch.from_numpy(prep["X_test"])
    y_test = torch.from_numpy(prep["y_test"]).unsqueeze(1)

    model = TCNModel(history_length=args.history_length, n_features=1)
    optimizer = torch.optim.Adam(model.parameters())
    loss_fn = nn.MSELoss()

    train_loader = DataLoader(
        TensorDataset(X_train, y_train),
        batch_size=args.batch_size,
        shuffle=True,
    )

    print("Training patients:", prep["train_patients"])
    print("Validation patients:", prep["validation_patients"])
    print("Test patients:", prep["test_patients"])
    print("Training shape:", tuple(X_train.shape), tuple(y_train.shape))
    print("Validation shape:", tuple(X_val.shape), tuple(y_val.shape))
    print("Testing shape:", tuple(X_test.shape), tuple(y_test.shape))

    best_val_loss = float("inf")
    best_state = None
    epochs_without_improvement = 0

    for epoch in range(1, args.epochs + 1):
        model.train()
        train_losses = []
        for xb, yb in train_loader:
            optimizer.zero_grad()
            loss = loss_fn(model(xb), yb)
            loss.backward()
            optimizer.step()
            train_losses.append(loss.item())

        model.eval()
        with torch.no_grad():
            val_pred = model(X_val)
            val_loss = loss_fn(val_pred, y_val).item()
            val_mae = (val_pred - y_val).abs().mean().item()

        improved = val_loss < best_val_loss - 1e-6
        if improved:
            best_val_loss = val_loss
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1

        print(
            f"Epoch {epoch:03d} - loss: {np.mean(train_losses):.4f} "
            f"- val_loss: {val_loss:.4f} - val_mae: {val_mae:.4f}"
        )

        if epochs_without_improvement >= args.patience:
            print(f"Early stopping at epoch {epoch} (patience {args.patience})")
            break

    if best_state is not None:
        model.load_state_dict(best_state)

    model.eval()
    with torch.no_grad():
        val_predictions = model(X_val).squeeze(1).numpy()
        test_predictions = model(X_test).squeeze(1).numpy()

    y_val_np = prep["y_val"]
    y_test_np = prep["y_test"]

    val_mae, val_rmse = evaluate_predictions(y_val_np, val_predictions)
    test_mae, test_rmse = evaluate_predictions(y_test_np, test_predictions)

    baseline_val_mae = mean_absolute_error(y_val_np, prep["baseline_val"])
    baseline_val_rmse = np.sqrt(mean_squared_error(y_val_np, prep["baseline_val"]))

    baseline_test_mae = mean_absolute_error(y_test_np, prep["baseline_test"])
    baseline_test_rmse = np.sqrt(mean_squared_error(y_test_np, prep["baseline_test"]))

    comparison = pd.DataFrame(
        {
            "model": ["Persistence", "TCN"],
            "validation_MAE": [baseline_val_mae, val_mae],
            "validation_RMSE": [baseline_val_rmse, val_rmse],
            "test_MAE": [baseline_test_mae, test_mae],
            "test_RMSE": [baseline_test_rmse, test_rmse],
        }
    )

    print("\nModel comparison:")
    print(comparison.to_string(index=False))

    print("\nBest validation loss:", best_val_loss)

    if args.save_model is not None:
        model_path = args.save_model
        model_path.parent.mkdir(parents=True, exist_ok=True)

        torch.save(model.state_dict(), model_path)

        scaler_path = model_path.with_name(model_path.stem + "_scaler.pkl")
        with open(scaler_path, "wb") as f:
            pickle.dump(prep["scaler"], f)

        config = {
            "history_length": args.history_length,
            "forecast_steps": args.forecast_steps,
            "n_features": 1,
            "architecture": "3x CausalConv1d(32, kernel=3) -> Dense(32) -> Dense(1)",
            "framework": f"torch {torch.__version__}",
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "patients_arg": args.patients,
            "train_patients": prep["train_patients"],
            "validation_patients": prep["validation_patients"],
            "test_patients": prep["test_patients"],
            "metrics": {
                "validation_MAE": val_mae,
                "validation_RMSE": val_rmse,
                "test_MAE": test_mae,
                "test_RMSE": test_rmse,
            },
        }
        config_path = model_path.with_name(model_path.stem + "_config.json")
        config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

        print("\nSaved model to:", model_path)
        print("Saved scaler to:", scaler_path)
        print("Saved config to:", config_path)


if __name__ == "__main__":
    main()
