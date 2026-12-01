"""Select the latest glucose window and run the committed TCN on CPU."""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

MODEL_NAME = "tcn_model_all_eligible_users_persistence_fallback"
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / MODEL_NAME
MAX_GLUCOSE_GAP = pd.Timedelta(minutes=30)


def latest_glucose_window(history: pd.DataFrame, length: int) -> pd.DataFrame | None:
    readings = history[["time", "glucose"]].assign(
        _time=pd.to_datetime(history["time"], format="mixed", errors="coerce", utc=True),
        glucose=pd.to_numeric(history["glucose"], errors="coerce"),
    )
    valid = readings["_time"].notna() & np.isfinite(readings["glucose"])
    window = (
        readings.loc[valid]
        .sort_values("_time", kind="stable")
        .drop_duplicates("_time", keep="first")
        .tail(length)
    )
    # A gap inside the window means the newest segment has too few readings.
    if len(window) < length or window["_time"].diff().gt(MAX_GLUCOSE_GAP).any():
        return None
    return window


class GlucosePredictor:
    def __init__(self):
        # The other endpoints can still start without the model dependencies.
        import torch

        from utils.tcn_training import TCNModel

        config_path = MODEL_PATH.with_name(f"{MODEL_NAME}_config.json")
        config = json.loads(config_path.read_text(encoding="utf-8"))
        self.history_length = config["history_length"]
        self.horizon_minutes = config["horizon_minutes"]
        self.glucose_mean = np.asarray(config["glucose_scaler"]["mean"], dtype=np.float32)
        self.glucose_scale = np.asarray(config["glucose_scaler"]["scale"], dtype=np.float32)

        self.model = TCNModel(history_length=self.history_length, n_features=1)
        weights = torch.load(MODEL_PATH.with_suffix(".pt"), map_location="cpu", weights_only=True)
        self.model.load_state_dict(weights)
        self.model.eval()

    def predict(self, glucose: np.ndarray) -> float:
        import torch

        readings = glucose.astype(np.float32).reshape(self.history_length, 1)
        readings -= self.glucose_mean
        readings /= self.glucose_scale
        with torch.inference_mode():
            prediction = self.model(torch.from_numpy(readings).unsqueeze(0)).item()
        if not math.isfinite(prediction):
            raise RuntimeError("Glucose model returned a non-finite prediction")
        return prediction
