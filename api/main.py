from datetime import datetime
from typing import Dict, List, Optional

import pandas as pd
from fastapi import FastAPI
from pydantic import BaseModel

from api.flagging.flagging import Flag, PatientMonitor, SEVERITY_NAMES

app = FastAPI()

# Keep a separate monitor for each patient so readings from multiple POST
# requests are analyzed as one continuing stream. This state is process-local:
# it is lost on restart and isn't shared between server workers.
monitors: Dict[str, PatientMonitor] = {}


class ReadingRequest(BaseModel):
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


@app.post(
    "/v1/patients/{patient_id}/readings",
    response_model=ReadingsResponse,
)
def post_readings(patient_id: str, req: ReadingRequest) -> ReadingsResponse:
    """Accept one patient reading and return flags produced by that update."""
    monitor = monitors.get(patient_id)
    if monitor is None:
        # The first reading creates this patient's live monitor.
        monitor = PatientMonitor(patient_id)
        monitors[patient_id] = monitor

    # PatientMonitor.add() expects a DataFrame, even for a single reading.
    row = pd.DataFrame([req.dict()])
    flags = monitor.add(row)

    # Include both newly finalized flags and events still in progress.
    return ReadingsResponse(
        flags=[serialize_flag(flag) for flag in flags],
        ongoing=[serialize_flag(flag) for flag in monitor.ongoing()],
    )
