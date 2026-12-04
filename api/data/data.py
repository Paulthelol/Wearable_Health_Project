from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
from pydantic import BaseModel

from api.flagging.flagging import PatientMonitor

DATASET_FOLDER = (Path() / "datasets" / "processedData").resolve()
HISTORICAL_DATA = DATASET_FOLDER / "pastData"
NEW_DATA = DATASET_FOLDER / "newData"

class HealthDataPoint(BaseModel):
    # Every reading needs a timestamp; glucose is optional because carb and
    # insulin entries often arrive on their own row without a glucose value.
    # Other sensor streams are optional too, and checks that need missing
    # streams will be skipped.
    time: datetime
    glucose: Optional[float] = None
    strip_glucose: Optional[float] = None
    rapid_insulin: Optional[float] = None
    long_insulin: Optional[float] = None
    carbs_grams: Optional[float] = None
    carbs_portions: Optional[float] = None
    ketones: Optional[float] = None
    meal_insulin: Optional[float] = None
    correction_insulin: Optional[float] = None
    user_changed_insulin: Optional[float] = None
    heart_rate: Optional[float] = None
    steps: Optional[float] = None
    calories: Optional[float] = None

class DataManager:
    def __init__(self):
        # Keep a separate monitor for each patient so readings from multiple POST
        # requests are analyzed as one continuing stream. This state is process-local:
        # it is lost on restart and isn't shared between server workers.
        self.monitors: dict[str, PatientMonitor] = {}

        self.live_data: dict[str, pd.DataFrame] = {}

    def populate(self, data_path: Path = HISTORICAL_DATA):
        for filepath in data_path.glob("*.csv"):
            patient_id = filepath.stem.split("_")[0]
            df = pd.read_csv(filepath).rename(columns={"timestamp": "time"})
            monitor = PatientMonitor(patient_id)
            monitor.add(df)
            monitor.learn_baselines = False
            self.monitors[patient_id] = monitor

    def fetch_live_data(self, data_path: Path = NEW_DATA):
        for filepath in data_path.glob("*.csv"):
            patient_id = filepath.stem.split("_")[0]
            df = pd.read_csv(filepath).rename(columns={"timestamp": "time"})
            self.live_data[patient_id] = df

    def get_monitor(self, patient_id: str) -> PatientMonitor | None:
        return self.monitors.get(patient_id)

    def get_or_create_monitor(self, patient_id: str) -> PatientMonitor:
        if patient_id not in self.monitors:
            self.monitors[patient_id] = PatientMonitor(patient_id)
        return self.monitors[patient_id]
    
    def get_live_data(self, patient_id: str) -> pd.DataFrame | None:
        return self.live_data.get(patient_id)
