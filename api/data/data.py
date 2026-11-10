from datetime import datetime
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

class HealthDataPoint(BaseModel):
    # Every reading needs a timestamp and glucose value; other sensor streams
    # are optional, and checks that need missing streams will be skipped.
    time: datetime
    glucose: float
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


