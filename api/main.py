from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent / ".env.local"
load_dotenv(ENV_FILE)

from typing import Dict, List, Optional

import pandas as pd
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, TypeAdapter

from api.analysis.routes import router as analysis_router
from api.data.data import DataManager, HealthDataPoint
from api.flagging.flagging import Flag, PatientMonitor, SEVERITY_NAMES
from api.prediction import GlucosePredictor, MODEL_NAME, latest_glucose_window


data_manager: DataManager = DataManager()
glucose_predictor: GlucosePredictor | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global glucose_predictor

    # Load datasets
    data_manager.populate()
    data_manager.fetch_live_data()
    try:
        glucose_predictor = GlucosePredictor()
    except Exception:
        glucose_predictor = None
    yield


app = FastAPI(lifespan=lifespan)
app.include_router(analysis_router)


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


class PredictionResponse(BaseModel):
    patient_id: str
    based_on_time: datetime
    prediction_time: datetime
    horizon_minutes: int
    predicted_glucose: float
    model: str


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
    monitor = data_manager.get_monitor(patient_id)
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


@app.get(
    "/v1/patients/{patient_id}/prediction",
    response_model=PredictionResponse,
)
def get_prediction(patient_id: str) -> PredictionResponse:
    """Forecast glucose from the latest readings accepted for this patient."""
    monitor = data_manager.get_monitor(patient_id)
    if monitor is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient with existing data not found",
        )

    # Use the global glucose predictor, which may be None if the model failed to load.
    predictor = glucose_predictor
    if predictor is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Glucose prediction model unavailable",
        )

    window = (
        latest_glucose_window(monitor.get_history(), predictor.history_length)
        if monitor.now is not None else None
    )
    if window is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"The latest glucose segment needs at least {predictor.history_length} usable readings",
        )

    based_on_time = pd.Timestamp(window["time"].iloc[-1]).to_pydatetime()
    return PredictionResponse(
        patient_id=patient_id,
        based_on_time=based_on_time,
        prediction_time=based_on_time + timedelta(minutes=predictor.horizon_minutes),
        horizon_minutes=predictor.horizon_minutes,
        predicted_glucose=predictor.predict(window["glucose"].to_numpy()),
        model=MODEL_NAME,
    )


@app.get(
    "/v1/patients/{patient_id}/live",
    response_model=list[HealthDataPoint]
)
def get_live_data(patient_id: str) -> list[HealthDataPoint]:
    df = data_manager.get_live_data(patient_id)
    if df is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient with live data not found"
        )
    
    # Convert the dataframe to a list of HealthDataPoints
    df_dict = df.to_dict(orient="records")
    response_adapter = TypeAdapter(list[HealthDataPoint])
    models = response_adapter.validate_python(df_dict, extra="ignore")
    return models


@app.post(
    "/v1/patients/{patient_id}/readings",
    response_model=ReadingsResponse,
)
def post_readings(patient_id: str, input_data: HealthDataPoint) -> ReadingsResponse:
    """Accept one patient reading and return flags produced by that update."""
    monitor = data_manager.get_or_create_monitor(patient_id)

    # Stored data has no timezone, and pandas can't compare times with and
    # without one, so a timezone-aware reading (e.g. "...Z") is converted to UTC
    # and its timezone dropped.
    reading = input_data.model_dump()
    if reading["time"].tzinfo is not None:
        reading["time"] = reading["time"].astimezone(timezone.utc).replace(tzinfo=None)

    # PatientMonitor.add() expects a DataFrame, even for a single reading.
    # Optional fields sent as null would otherwise become object columns holding
    # None, which breaks numeric comparisons in the flagger (e.g. carbs > 0).
    row = pd.DataFrame([reading])
    values = [column for column in row.columns if column != "time"]
    row[values] = row[values].astype(float)
    flags = monitor.add(row)

    # Include both newly finalized flags and events still in progress.
    return ReadingsResponse(
        flags=[serialize_flag(flag) for flag in flags],
        ongoing=[serialize_flag(flag) for flag in monitor.ongoing()],
    )
