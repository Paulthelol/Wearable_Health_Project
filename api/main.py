from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, TypeAdapter

from flagging.flagging import Flag, PatientMonitor, SEVERITY_NAMES


DATASET_FOLDER = (Path("..") / "datasets" / "processedData" / "segmentedData").resolve()


# Keep a separate monitor for each patient so readings from multiple POST
# requests are analyzed as one continuing stream. This state is process-local:
# it is lost on restart and isn't shared between server workers.
monitors: Dict[str, PatientMonitor] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    for i in range(1, 29):
        # TODO: fetch data and populate monitors
        pass
    yield


app = FastAPI(lifespan=lifespan)


class HealthDataPoint(BaseModel):
    # Every reading needs a timestamp and glucose value; other sensor streams
    # are optional, and checks that need missing streams will be skipped.
    time: datetime
    glucose: float
    carb_input: Optional[float] = None
    bolus_volume_delivered: Optional[float] = None
    steps: Optional[float] = None
    heart_rate: Optional[float] = None
    calories: Optional[float] = None


class FlagResponse(BaseModel):
    # The fields returned for one finalized or currently ongoing flag.
    check: str
    start: datetime
    end: datetime
    severity: str
    details: Dict[str, int]
    value: Optional[float]
    duration_min: int


class ReadingsResponse(BaseModel):
    # "flags" are finalized and ready to report; "ongoing" events may change
    # when more readings arrive.
    flags: List[FlagResponse]
    ongoing: List[FlagResponse]


def serialize_flag(flag: Flag) -> FlagResponse:
    # Convert the flagging module's Flag object to a JSON-friendly API model.
    return FlagResponse(
        check=flag.check,
        start=flag.start.to_pydatetime(),
        end=flag.end.to_pydatetime(),
        severity=SEVERITY_NAMES[flag.severity],
        details=flag.details,
        value=flag.value,
        duration_min=flag.duration_min,
    )


@app.get(
    "/v1/patients/{patient_id}/history",
    response_model=list[HealthDataPoint]
)
def get_history(patient_id: str) -> list[HealthDataPoint]:
    monitor = monitors.get(patient_id)
    if monitor is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient with existing data not found"
        )
    
    # Fetch history, get the latest timestamp, and filter data points by the last 24 hours
    history = monitor.get_history().copy()
    history["time"] = pd.to_datetime(history["time"])
    latest_time = history["time"].max()
    last_24h: pd.DataFrame = history[history["time"] >= latest_time - pd.Timedelta(hours=24)]
    last_24h = last_24h.sort_values(by="time")
    
    # Convert the dataframe to a list of HealthDataPoints
    history_dicts = last_24h.to_dict(orient="records")
    response_adapter = TypeAdapter(list[HealthDataPoint])
    history_models = response_adapter.validate_python(history_dicts, extra="ignore")
    return history_models


@app.post(
    "/v1/patients/{patient_id}/readings",
    response_model=ReadingsResponse,
)
def post_readings(patient_id: str, input_data: HealthDataPoint) -> ReadingsResponse:
    """Accept one patient reading and return flags produced by that update."""
    monitor = monitors.get(patient_id)
    if monitor is None:
        # The first reading creates this patient's live monitor.
        monitor = PatientMonitor(patient_id)
        monitors[patient_id] = monitor

    # PatientMonitor.add() expects a DataFrame, even for a single reading.
    row = pd.DataFrame([input_data.model_dump()])
    flags = monitor.add(row)

    # Include both newly finalized flags and events still in progress.
    return ReadingsResponse(
        flags=[serialize_flag(flag) for flag in flags],
        ongoing=[serialize_flag(flag) for flag in monitor.ongoing()],
    )
