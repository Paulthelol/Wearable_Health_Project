from datetime import datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class HealthReading(BaseModel):
    """A single health reading submitted for analysis."""

    time: datetime
    glucose: float
    heart_rate: Optional[float] = None
    steps: Optional[float] = None
    calories: Optional[float] = None


class FlagEvent(BaseModel):
    """A finalized or ongoing event from the flagging module."""

    check: str
    start: datetime
    end: datetime
    severity: Literal["info", "warning", "critical"]
    details: Dict[str, int]
    value: Optional[float] = None
    duration_min: int


class HealthAnalysisRequest(BaseModel):
    """Health data submitted for LLM analysis."""

    readings: List[HealthReading] = Field(min_length=1)
    flags: List[FlagEvent] = Field(default_factory=list)
    ongoing: List[FlagEvent] = Field(default_factory=list)


class Observation(BaseModel):
    category: str
    description: str
    severity: Literal["info", "warning", "critical"]


class Suggestion(BaseModel):
    category: str
    suggestion: str
    safety_note: Optional[str] = None


class Warning(BaseModel):
    severity: Literal["info", "warning", "critical"]
    message: str


class HealthAnalysisResponse(BaseModel):
    patient_id: str
    summary: str
    observations: List[Observation]
    suggestions: List[Suggestion]
    warnings: List[Warning]
    disclaimer: str