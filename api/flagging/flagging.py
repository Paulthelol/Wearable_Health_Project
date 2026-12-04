"""
Flag-based analysis of CGM + wearable data.

Each check takes one patient's time series and returns a list of Flags: periods
of time worth pointing out to the user (a low, a missed bolus, a spike after a
meal, ...). Flags have a severity so the dashboard can sort and color them, and
compute_composite_score() rolls them up into one 0-100 number per patient.

Design choices (vs. a plain "outside the average range" rule):
  - Personal ranges use the median and MAD instead of mean/std, so the same
    glucose spikes we are trying to flag don't inflate the "normal" range.
  - Glucose is flagged every time it crosses a threshold (>= 180 high,
    <= 70 low), even if it is bouncing around the line. Other events need
    to last a while (15 min by default), so one noisy reading doesn't create
    a flag.
  - Everything is measured in real time, not reading counts, so 5-min and
    15-min CGMs (and a mix of both) give the same durations and rates.
  - Time spent outside the thresholds gets its own daily flag
    (check_time_out_of_range), separate from the individual crossings.
  - Glucose rate of change is flagged, not just the level - a fast drop matters
    before glucose actually reaches 70.
  - Streams are read together: high heart rate during exercise is expected and
    not flagged; a low shortly after a bolus is flagged differently than a low
    with no insulin on board.

Missing columns:
  Only "time" and "glucose" are required. Every check lists the columns it needs
  in REQUIRES; a check whose columns are missing (or entirely blank) is skipped
  instead of failing. skipped_checks(df) says which ones were skipped, so a
  dashboard can show "not available" rather than "no flags". Adding a new data
  stream later means adding its checks to REQUIRES, nothing else.

Two ways to run it:
  - Batch: a patient's whole history at once - run_all_checks(PatientTimeSeries).
  - Live: readings arrive over time (one at a time or in chunks) - feed them to a
    PatientMonitor with add(); each call returns only the flags that are new.
    Personal baselines are learned from the data seen so far, so a brand-new
    user works from the first reading (standard values until there is enough
    history, see Baselines).

Not a diagnostic tool - thresholds below are standard reference values used to
point out patterns, not medical advice.

Run on every patient file:  python flagging.py [input_dir] [output_dir]
Or use named paths:  python flagging.py -i input_dir -o output_dir
Replay the files as live data:  python flagging.py [input_dir] [output_dir] --live [N]
  (N readings per update, default 1 = one at a time, like a real sensor)
Writes one CSV per check (glucose_range.csv, activity.csv, ...) plus summary.csv.
"""

import argparse
import bisect
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("../../datasets/initialData")
OUTPUT_DIR = Path("../../datasets/processedData/flags")
SEPARATOR = ","
STEP_MINUTES = 5                 # usual CGM interval, used only when a reading's own can't be measured
MAX_GAP_MINUTES = 30             # a longer gap between glucose readings starts a new segment
                                 # (the same rule as utils/segment_datasets.py)

# Glucose ranges in mg/dL - International Consensus on Time in Range (2019).
# Team decision: the thresholds themselves count, so >= 180 is high, <= 70 is low.
GLUCOSE_VERY_LOW = 54            # critical below this
GLUCOSE_LOW = 70
GLUCOSE_HIGH = 180
GLUCOSE_VERY_HIGH = 250          # critical above this
MIN_EVENT_MINUTES = 15           # the consensus CGM event length

# Most of the day a person should spend in each band, in % (same consensus)
TIME_OUT_OF_RANGE_LIMITS = {"very_low": 1, "low": 4, "high": 25, "very_high": 5}

FASTING_HOURS = 4                # no carbs for this long = "fasting"
FASTING_TARGET = (80, 130)       # ADA pre-meal target range
POSTPRANDIAL_HOURS = 2           # how long after a meal to look for the peak
POSTPRANDIAL_RISE = 60           # rise above the pre-meal value that counts as a spike

RAPID_RATE = 2.0                 # mg/dL per minute
VERY_RAPID_RATE = 3.0
RATE_WINDOW_MINUTES = 15         # glucose rate = slope over the last ~15 min of readings

BOLUS_LOOKBACK_HOURS = 3         # "has the patient bolused in the last 3 hours?"
MAD_K = 3.0                      # how far from a personal baseline counts as unusual

# Before a new user has enough history for a personal baseline
STANDARD_RESTING_HR_LIMIT = 100  # bpm - resting tachycardia
MIN_RESTING_MINUTES = 500        # ~8 h of still time before learning resting HR
DAY_MINUTES = 24 * 60
MIN_BASELINE_DAYS = 5            # full days needed before "unusual activity day" flags

# Columns every file must have. Everything else is optional (see REQUIRES).
REQUIRED_COLUMNS = {"time", "glucose"}

# The columns each check needs. A check runs only when all of them exist and
# have at least one real value. Add a line here when you add a new check.
REQUIRES = {
    "glucose_range":       {"glucose"},
    "time_out_of_range":   {"glucose"},
    "fasting_glucose":     {"glucose", "carb_input"},
    "postprandial_spikes": {"glucose", "carb_input", "bolus_volume_delivered"},
    "rapid_change":        {"glucose"},
    "cardiovascular":      {"glucose", "steps", "heart_rate"},
    "activity":            {"glucose", "calories"},   # bolus is optional: recent_bolus stays 0 without it
    "insulin_timing":      {"glucose", "bolus_volume_delivered"},
    "insulin_resistance":  {"glucose", "bolus_volume_delivered", "carb_input"},
}

# The 0/1 columns each check writes to its CSV (after the common columns:
# patient, severity, start, end, duration_min, value). A column is 1 when that
# condition holds for the flag, otherwise 0.
CHECK_COLUMNS = {
    "glucose_range": ["low", "high", "critical"],
    "time_out_of_range": ["very_low_exceeded", "low_exceeded", "high_exceeded",
                          "very_high_exceeded", "within_targets"],
    "fasting_glucose": ["high", "low", "critical"],
    "postprandial_spikes": ["no_bolus_near_meal", "critical"],
    "rapid_change": ["falling", "rising", "very_fast", "heading_low"],
    "cardiovascular": ["during_low_glucose"],
    "activity": ["high_activity_stretch", "recent_bolus", "glucose_falling", "low_risk",
                 "low_activity_day", "high_activity_day"],
    "insulin_timing": ["no_bolus_recorded", "missed_bolus", "low_after_bolus"],
    "insulin_resistance": ["no_effect_or_rise"],
}

INFO, WARNING, CRITICAL = 1, 2, 3
SEVERITY_NAMES = {INFO: "info", WARNING: "warning", CRITICAL: "critical"}
SEVERITY_WEIGHTS = {INFO: 1, WARNING: 3, CRITICAL: 6}
# ----------------------------------------------------------------------------


@dataclass
class Flag:
    check: str
    start: pd.Timestamp
    end: pd.Timestamp
    severity: int
    details: Dict[str, int]      # 0/1 columns for this check (see CHECK_COLUMNS)
    value: Optional[float] = None
    daily: bool = False          # covers a whole day (only final once the day is over)
    step_min: float = STEP_MINUTES  # time the last reading covers (set by run_all_checks)

    @property
    def duration_min(self) -> int:
        return int(round((self.end - self.start).total_seconds() / 60 + self.step_min))


@dataclass
class Baselines:
    """A patient's own "normal", learned from their history. None means there
    isn't enough data yet (a new user): the check uses a standard value instead,
    or waits until it can learn one."""
    resting_hr: Tuple[Optional[float], float] = (None, STANDARD_RESTING_HR_LIMIT)  # (usual, upper)
    calories_upper: Optional[float] = None                       # per 5-min reading
    daily_calories: Optional[Tuple[float, float, float]] = None  # (usual, low, high)
    fasting_usual: Optional[float] = None
    isf_usual: Optional[float] = None                            # mg/dL per unit


@dataclass
class PatientTimeSeries:
    patient_id: str
    df: pd.DataFrame
    baselines: Optional[Baselines] = None        # learned from df if not given
    history_start: Optional[pd.Timestamp] = None  # first reading ever (df may be a recent window)
    has_bolus: Optional[bool] = None              # any bolus ever recorded

    def __post_init__(self):
        if self.baselines is None:
            self.baselines = compute_baselines(self.df)
        if self.history_start is None and not self.df.empty:
            self.history_start = self.df["time"].iloc[0]
        if self.has_bolus is None:
            self.has_bolus = ("bolus_volume_delivered" in self.df.columns
                              and bool((self.df["bolus_volume_delivered"] > 0).any()))

    @classmethod
    def from_csv(cls, path: Path) -> "PatientTimeSeries":
        df = pd.read_csv(path, sep=SEPARATOR)
        return cls(patient_id=path.stem, df=prepare(df))

    @property
    def days(self) -> float:
        if "step_min" in self.df.columns:
            return self.df["step_min"].sum() / DAY_MINUTES
        return len(self.df) * STEP_MINUTES / DAY_MINUTES


# ---- Shared helpers --------------------------------------------------------

def has(df: pd.DataFrame, *cols: str) -> bool:
    """True when every column exists and has at least one real value."""
    return all(c in df.columns and df[c].notna().any() for c in cols)


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Map API and segmented-data names to the flagger's canonical names."""
    df = df.copy()
    if "timestamp" in df.columns:
        if "time" in df.columns:
            raise ValueError("Input cannot contain both 'time' and 'timestamp' columns")
        df = df.rename(columns={"timestamp": "time"})

    if "bolus_volume_delivered" not in df.columns:
        insulin_columns = [c for c in ("meal_insulin", "correction_insulin") if c in df.columns]
        if insulin_columns:
            insulin_fallback = df[insulin_columns].sum(axis=1, min_count=1)
            if "rapid_insulin" in df.columns:
                df["bolus_volume_delivered"] = df["rapid_insulin"].where(
                    df["rapid_insulin"] > 0, insulin_fallback)
            else:
                df["bolus_volume_delivered"] = insulin_fallback
        elif "rapid_insulin" in df.columns:
            df["bolus_volume_delivered"] = df["rapid_insulin"]
    if "carb_input" not in df.columns:
        carb_columns = [c for c in ("carbs_grams", "carbs_portions") if c in df.columns]
        if carb_columns:
            df["carb_input"] = df[carb_columns[0]]
            for column in carb_columns[1:]:
                df["carb_input"] = df["carb_input"].where(df["carb_input"] > 0, df[column])
    return df


def prepare(df: pd.DataFrame, last_bolus: Optional[pd.Timestamp] = None,
            last_carbs: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """Sort by time and add the derived columns every check relies on.
    last_bolus / last_carbs: the latest one before df starts, when df is only a
    recent window of a longer history (live mode). Optional columns that are
    missing just leave their derived columns blank."""
    df = normalize_columns(df)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Missing required column(s): {', '.join(sorted(missing))}")

    df = df.copy()
    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time").reset_index(drop=True)
    df["segment"] = assign_segments(df)
    df["step_min"] = reading_minutes(df)
    df["glucose_rate"] = rolling_slope(df)
    if "bolus_volume_delivered" in df.columns:
        df["minutes_since_bolus"] = minutes_since(df, df["bolus_volume_delivered"] > 0, last_bolus)
    else:
        df["minutes_since_bolus"] = np.nan
    if "carb_input" in df.columns:
        df["minutes_since_carbs"] = minutes_since(df, df["carb_input"] > 0, last_carbs)
    else:
        df["minutes_since_carbs"] = np.nan
    df["date"] = df["time"].dt.date
    return df


def assign_segments(df: pd.DataFrame) -> pd.Series:
    """Segment ids for a time-sorted frame. A new segment starts after more than
    MAX_GAP_MINUTES between glucose readings, or where the input's own "segment"
    column changes. Rows with no source segment (live readings from the API) or
    segment -1 (no glucose, from utils/segment_datasets.py) continue the current
    segment, so segmented history and new readings join up."""
    has_glucose = df["glucose"].notna()
    last_glucose = df["time"].where(has_glucose).ffill().shift()
    gap = has_glucose & ((df["time"] - last_glucose) > pd.Timedelta(minutes=MAX_GAP_MINUTES))
    if "segment" in df.columns:
        source = pd.to_numeric(df["segment"], errors="coerce")
        source = source.where(source >= 0).ffill()
        gap |= source.ne(source.shift()) & source.shift().notna()
    if not gap.empty:
        gap.iloc[0] = True
    return gap.cumsum()


def reading_minutes(df: pd.DataFrame) -> pd.Series:
    """Minutes each glucose reading stands for: the time until the next glucose
    reading in its segment. A segment's last reading gets the segment's usual
    interval (STEP_MINUTES if it has only one reading). Rows without glucose
    get 0, so a sum of these is the time covered by glucose data."""
    g = df.loc[df["glucose"].notna(), ["time", "segment"]]
    step = (g.groupby("segment")["time"].shift(-1) - g["time"]).dt.total_seconds() / 60
    step = step.fillna(step.groupby(g["segment"]).transform("median")).fillna(STEP_MINUTES)
    return step.reindex(df.index, fill_value=0.0).astype(float)


def rolling_slope(df: pd.DataFrame) -> pd.Series:
    """Line-of-best-fit slope of glucose over the last ~RATE_WINDOW_MINUTES of
    readings, in mg/dL per minute, using the readings' real times. Smoother than
    a plain difference, so CGM noise doesn't look like a fast change. The window
    is a whole number of readings (4 at 5-min cadence, 2 at 15-min) and never
    crosses a gap; rows without glucose carry their segment's last rate forward."""
    out = pd.Series(np.nan, index=df.index)
    g = df[df["glucose"].notna()]
    for _, seg in g.groupby("segment"):
        if len(seg) < 2:
            continue
        x = (seg["time"] - seg["time"].iloc[0]).dt.total_seconds().to_numpy() / 60
        y = seg["glucose"].to_numpy(float)
        cadence = np.median(np.diff(x))
        window = max(2, int(round(RATE_WINDOW_MINUTES / cadence)) + 1) if cadence > 0 else 2
        if len(seg) < window:                      # not enough readings yet (new user)
            continue
        xs = np.lib.stride_tricks.sliding_window_view(x, window)
        ys = np.lib.stride_tricks.sliding_window_view(y, window)
        xc = xs - xs.mean(axis=1, keepdims=True)
        denom = (xc ** 2).sum(axis=1)
        num = (xc * (ys - ys.mean(axis=1, keepdims=True))).sum(axis=1)
        slope = np.divide(num, denom, out=np.full_like(num, np.nan), where=denom > 0)
        out.loc[seg.index[window - 1:]] = slope
    return out.groupby(df["segment"]).ffill()


def minutes_since(df: pd.DataFrame, happened: pd.Series,
                  before: Optional[pd.Timestamp] = None) -> pd.Series:
    """Minutes since the most recent row where `happened` was true (NaN if never).
    `before` is the last time it happened before df starts, if known."""
    last = df["time"].where(happened).ffill()
    if before is not None:
        last = last.fillna(before)
    return (df["time"] - last).dt.total_seconds() / 60


def runs(mask: pd.Series, df: pd.DataFrame, min_minutes: float = MIN_EVENT_MINUTES):
    """(start, end) row positions of every stretch where `mask` is true for at
    least `min_minutes` (including the time the last reading covers), without
    crossing a data gap. Rows without glucose are skipped, so an event row in
    the middle of a stretch doesn't split it."""
    rows = np.flatnonzero(df["glucose"].notna().to_numpy())
    m = mask.fillna(False).to_numpy(bool)[rows]
    if not m.any():
        return []
    seg = df["segment"].to_numpy()[rows]
    change = np.r_[True, (m[1:] != m[:-1]) | (seg[1:] != seg[:-1])]
    starts = np.flatnonzero(change)
    ends = np.r_[starts[1:] - 1, len(m) - 1]
    s, e = rows[starts], rows[ends]
    times = df["time"].to_numpy()
    minutes = (times[e] - times[s]) / np.timedelta64(1, "m") + df["step_min"].to_numpy(float)[e]
    keep = m[starts] & (minutes >= min_minutes)
    return list(zip(s[keep], e[keep]))


def robust_range(values: pd.Series, k: float = MAD_K):
    """(median, lower, upper) for a personal baseline. MAD x 1.4826 is the
    robust equivalent of a standard deviation."""
    values = values.dropna()
    median = values.median()
    spread = 1.4826 * (values - median).abs().median()
    if spread == 0:
        spread = values.std()
    return median, median - k * spread, median + k * spread


def duration_minutes(df: pd.DataFrame, start: int, end: int) -> int:
    elapsed = (df["time"][end] - df["time"][start]).total_seconds() / 60
    return int(round(elapsed + df["step_min"][end]))


def is_low(glucose: pd.Series) -> pd.Series:
    return glucose <= GLUCOSE_LOW


def is_high(glucose: pd.Series) -> pd.Series:
    return glucose >= GLUCOSE_HIGH


def glucose_bands(glucose: pd.Series, minutes: Optional[pd.Series] = None) -> dict:
    """% of time in each band (each reading weighted by the minutes it covers;
    % of readings if not given). "low" includes "very_low" and "high" includes
    "very_high", matching how the consensus targets are written."""
    keep = glucose.notna()
    g = glucose[keep]
    w = pd.Series(1.0, index=g.index) if minutes is None else minutes[keep].astype(float)
    total = w.sum()
    if g.empty or total <= 0:
        return {"very_low": np.nan, "low": np.nan, "in_range": np.nan,
                "high": np.nan, "very_high": np.nan}

    def pct(mask: pd.Series) -> float:
        return 100 * w[mask].sum() / total

    return {
        "very_low": pct(g < GLUCOSE_VERY_LOW),
        "low": pct(is_low(g)),
        "in_range": pct(~is_low(g) & ~is_high(g)),
        "high": pct(is_high(g)),
        "very_high": pct(g > GLUCOSE_VERY_HIGH),
    }


def hours_minutes(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} h {m} min" if h else f"{m} min"


def full_day_calories(df: pd.DataFrame) -> pd.Series:
    """Calories burned per date, for days with calorie data covering at least 80%
    of the day."""
    covered = df["step_min"].where(df["calories"].notna(), 0.0)
    daily = pd.DataFrame({"sum": df["calories"], "minutes": covered}).groupby(df["date"]).sum()
    return daily.loc[daily["minutes"] >= 0.8 * DAY_MINUTES, "sum"]


def fasting_days(df: pd.DataFrame) -> pd.Series:
    """Median fasting glucose (4+ h since carbs) per date, for dates with at
    least 1 h of fasting readings."""
    fasting = df[df["minutes_since_carbs"] >= FASTING_HOURS * 60]
    daily = fasting.groupby("date").agg(median=("glucose", "median"), minutes=("step_min", "sum"))
    return daily.loc[daily["minutes"] >= 60, "median"]


def find_corrections(df: pd.DataFrame):
    """(bolus row, row ~3 h later, mg/dL lowered per unit) for every correction
    bolus - a bolus with no carbs nearby and no other bolus in the next 3 h."""
    times = df["time"].to_numpy()
    glucose = df["glucose"].to_numpy(float)
    step = df["step_min"].to_numpy(float)
    carb_times = df.loc[df["carb_input"] > 0, "time"].to_numpy()
    bolus_idx = np.flatnonzero(df["bolus_volume_delivered"].to_numpy() > 0)
    bolus_times = times[bolus_idx]
    three_h = np.timedelta64(3, "h")

    corrections = []
    for i in bolus_idx:
        t0, units = times[i], df["bolus_volume_delivered"][i]
        if units < 0.5 or glucose[i] <= 150:
            continue
        carbs_near = (carb_times >= t0 - np.timedelta64(1, "h")) & (carb_times <= t0 + three_h)
        other_bolus = (bolus_times > t0) & (bolus_times <= t0 + three_h)
        if carbs_near.any() or other_bolus.any():
            continue
        j = np.searchsorted(times, t0 + three_h)
        if j >= len(times):
            continue
        tolerance = np.timedelta64(int(max(10, step[j])), "m")   # one reading's worth
        if times[j] - (t0 + three_h) > tolerance:
            continue                              # no reading ~3 h later
        corrections.append((i, j, (glucose[i] - glucose[j]) / units))
    return corrections


def compute_baselines(df: pd.DataFrame) -> Baselines:
    """Learn a patient's personal baselines from a prepared history. Anything
    there isn't enough data for yet (or no column for) stays at its new-user
    default."""
    b = Baselines()
    if df.empty:
        return b
    if has(df, "steps", "heart_rate"):
        resting = df["steps"] == 0
        if df.loc[resting, "step_min"].sum() >= MIN_RESTING_MINUTES:
            usual, _, upper = robust_range(df.loc[resting, "heart_rate"])
            b.resting_hr = (usual, upper)
    if has(df, "calories"):
        if df.loc[df["calories"].notna(), "step_min"].sum() >= DAY_MINUTES:
            b.calories_upper = robust_range(df["calories"])[2]
        daily = full_day_calories(df)
        if len(daily) >= MIN_BASELINE_DAYS:
            b.daily_calories = robust_range(daily, k=2.0)
    if has(df, "carb_input"):
        fasting = fasting_days(df)
        if not fasting.empty:
            b.fasting_usual = fasting.median()
    if has(df, "bolus_volume_delivered", "carb_input"):
        isfs = [isf for _, _, isf in find_corrections(df)]
        if len(isfs) >= 3 and np.median(isfs) > 0:
            b.isf_usual = float(np.median(isfs))
    return b


# ---- Checks ----------------------------------------------------------------

def check_glucose_range(series: PatientTimeSeries) -> List[Flag]:
    """Every time glucose goes low (<= 70, critical < 54) or high (>= 180,
    critical > 250). No minimum length - if glucose bounces around 180, each
    crossing is its own flag."""
    df, flags = series.df, []
    for start, end in runs(is_low(df["glucose"]), df, min_minutes=0):
        lowest = df["glucose"].iloc[start:end + 1].min()
        critical = lowest < GLUCOSE_VERY_LOW
        flags.append(Flag(
            "glucose_range", df["time"][start], df["time"][end],
            CRITICAL if critical else WARNING,
            {"low": 1, "high": 0, "critical": int(critical)},
            lowest,
        ))
    for start, end in runs(is_high(df["glucose"]), df, min_minutes=0):
        highest = df["glucose"].iloc[start:end + 1].max()
        critical = highest > GLUCOSE_VERY_HIGH
        flags.append(Flag(
            "glucose_range", df["time"][start], df["time"][end],
            CRITICAL if critical else WARNING,
            {"low": 0, "high": 1, "critical": int(critical)},
            highest,
        ))
    return flags


def check_time_out_of_range(series: PatientTimeSeries) -> List[Flag]:
    """One flag per full day with how long glucose was outside 70-180. Info
    when the day met the consensus targets, warning when it missed one,
    critical when too much of it was very low or very high."""
    df, flags = series.df, []
    for date, day in df.groupby("date"):
        covered = day["step_min"].sum()          # minutes of the day with glucose data
        if covered < 0.8 * DAY_MINUTES:
            continue
        pct = glucose_bands(day["glucose"], day["step_min"])
        minutes = {band: p / 100 * covered for band, p in pct.items()}
        outside = minutes["low"] + minutes["high"]
        missed = [b for b, limit in TIME_OUT_OF_RANGE_LIMITS.items() if pct[b] > limit]
        if {"very_low", "very_high"} & set(missed):
            severity = CRITICAL
        else:
            severity = WARNING if missed else INFO
        details = {f"{b}_exceeded": int(b in missed) for b in TIME_OUT_OF_RANGE_LIMITS}
        details["within_targets"] = int(not missed)
        flags.append(Flag(
            "time_out_of_range", day["time"].iloc[0], day["time"].iloc[-1], severity,
            details, outside, daily=True,
        ))
    return flags


def check_fasting_glucose(series: PatientTimeSeries) -> List[Flag]:
    """Days whose fasting glucose (4+ h since carbs) sits outside 80-130 mg/dL."""
    df, flags = series.df, []
    low, high = FASTING_TARGET
    for date, median in fasting_days(df).items():
        if low <= median <= high:
            continue
        day = df[df["date"] == date]
        critical = median > GLUCOSE_HIGH or median < GLUCOSE_LOW
        flags.append(Flag(
            "fasting_glucose", day["time"].iloc[0], day["time"].iloc[-1],
            CRITICAL if critical else WARNING,
            {"high": int(median > high), "low": int(median < low), "critical": int(critical)},
            median, daily=True,
        ))
    return flags


def check_postprandial_spikes(series: PatientTimeSeries) -> List[Flag]:
    """Meals followed by a rise of 60+ mg/dL that peaks above 180 within 2 h."""
    df, flags = series.df, []
    times = df["time"].to_numpy()
    glucose = df["glucose"].to_numpy(float)
    bolus_times = df.loc[df["bolus_volume_delivered"] > 0, "time"].to_numpy()

    # Carb entries within 30 min of each other count as one meal
    meals, last = [], None
    for i in np.flatnonzero(df["carb_input"].to_numpy() > 0):
        if last is None or times[i] - times[last] > np.timedelta64(30, "m"):
            meals.append(i)
            last = i

    for i in meals:
        t0 = times[i]
        hi = np.searchsorted(times, t0 + np.timedelta64(POSTPRANDIAL_HOURS, "h"), side="right")
        window = glucose[i:hi]
        if df["step_min"].to_numpy()[i:hi].sum() < 0.75 * POSTPRANDIAL_HOURS * 60:
            continue                              # not enough data after the meal
        peak_pos = i + int(np.nanargmax(window))
        peak, rise = glucose[peak_pos], glucose[peak_pos] - glucose[i]
        if peak <= GLUCOSE_HIGH or rise < POSTPRANDIAL_RISE:
            continue

        near = np.abs(bolus_times - t0) <= np.timedelta64(30, "m")
        critical = peak > GLUCOSE_VERY_HIGH
        flags.append(Flag(
            "postprandial_spikes", df["time"][i], df["time"][peak_pos],
            CRITICAL if critical else WARNING,
            {"no_bolus_near_meal": int(not near.any()), "critical": int(critical)},
            rise,
        ))
    return flags


def check_rapid_change(series: PatientTimeSeries) -> List[Flag]:
    """Glucose moving faster than 2 mg/dL/min. Fast falls are warnings (critical
    above 3, or when already under 100); fast rises are mostly meals, so they
    stay informational unless faster than 3."""
    df, flags = series.df, []
    rate = df["glucose_rate"]
    for direction, mask in (("falling", rate < -RAPID_RATE), ("rising", rate > RAPID_RATE)):
        for start, end in runs(mask, df, min_minutes=10):
            part = rate.iloc[start:end + 1]
            fastest = part.min() if direction == "falling" else part.max()
            very_fast = abs(fastest) > VERY_RAPID_RATE
            heading_low = direction == "falling" and df["glucose"][end] < 100
            if direction == "falling":
                severity = CRITICAL if very_fast or heading_low else WARNING
            else:
                severity = WARNING if very_fast else INFO
            flags.append(Flag(
                "rapid_change", df["time"][start], df["time"][end], severity,
                {"falling": int(direction == "falling"), "rising": int(direction == "rising"),
                 "very_fast": int(very_fast), "heading_low": int(heading_low)},
                fastest,
            ))
    return flags


def check_cardiovascular(series: PatientTimeSeries) -> List[Flag]:
    """Heart rate well above the patient's own resting baseline while not moving
    (the standard 100 bpm limit until a baseline is learned). Raised to a
    warning when it happens during a low (a common hypo symptom)."""
    df, flags = series.df, []
    resting = df["steps"] == 0
    _, upper = series.baselines.resting_hr

    for start, end in runs(resting & (df["heart_rate"] > upper), df):
        part = df.iloc[start:end + 1]
        during_low = bool(is_low(part["glucose"]).any())
        flags.append(Flag(
            "cardiovascular", df["time"][start], df["time"][end],
            WARNING if during_low else INFO,
            {"during_low_glucose": int(during_low)},
            part["heart_rate"].max(),
        ))
    return flags


def check_activity(series: PatientTimeSeries) -> List[Flag]:
    """High-activity stretches (calories burned above the personal range), with
    what glucose did during and in the hour after, so the dashboard can tie
    activity to glucose. Raised to a warning when insulin was given in the last
    3 h and glucose is falling - exercise plus insulin on board is the classic
    setup for a low (needs the bolus column; without it recent_bolus is 0).
    Waits for a day of data to learn what "usual" is."""
    df, flags = series.df, []
    upper = series.baselines.calories_upper
    after = pd.Timedelta(hours=1)

    # 30 min minimum - short bursts (walking to a meeting) aren't worth a flag
    for start, end in runs(df["calories"] > upper, df, min_minutes=30) if upper is not None else []:
        part = df.iloc[start:end + 1]
        recent_bolus = part["minutes_since_bolus"].iloc[0] <= BOLUS_LOOKBACK_HOURS * 60
        falling = part["glucose_rate"].mean() < -1 or part["glucose"].iloc[-1] < 100
        risky = recent_bolus and falling

        flags.append(Flag(
            "activity", df["time"][start], df["time"][end],
            WARNING if risky else INFO,
            {"high_activity_stretch": 1, "recent_bolus": int(recent_bolus),
             "glucose_falling": int(falling), "low_risk": int(risky),
             "low_activity_day": 0, "high_activity_day": 0},
            part["calories"].sum(),
        ))

    # Whole days that were unusually active or inactive (full days only, once
    # there are enough days to know what a usual day looks like)
    if series.baselines.daily_calories is not None:
        _, low, high = series.baselines.daily_calories
        for date, total in full_day_calories(df).items():
            if low <= total <= high:
                continue
            day = df[df["date"] == date]
            flags.append(Flag(
                "activity", day["time"].iloc[0], day["time"].iloc[-1], INFO,
                {"high_activity_stretch": 0, "recent_bolus": 0, "glucose_falling": 0,
                 "low_risk": 0, "low_activity_day": int(total < low),
                 "high_activity_day": int(total > high)},
                total, daily=True,
            ))
    return flags


def check_insulin_timing(series: PatientTimeSeries) -> List[Flag]:
    """The proposal's "bolus in the last 3 hours" check, applied where it matters:
    a high with no bolus in the last 3 h (possibly missed), and a low within 3 h
    of a bolus (possibly too much). Highs before the patient's first recorded
    bolus aren't judged - until then we don't know their insulin routine."""
    df, flags = series.df, []
    if df.empty:
        return []
    if not series.has_bolus:
        return [Flag("insulin_timing", series.history_start, df["time"].iloc[-1], INFO,
                     {"no_bolus_recorded": 1, "missed_bolus": 0, "low_after_bolus": 0})]

    lookback = BOLUS_LOOKBACK_HOURS * 60
    # Can't say "no bolus in the last 3 h" until there are 3 h of history to look at
    history_starts = series.history_start + pd.Timedelta(minutes=lookback)
    for start, end in runs(is_high(df["glucose"]), df, min_minutes=30):
        since = df["minutes_since_bolus"][start]
        if df["time"][start] < history_starts or pd.isna(since):
            continue
        if since > lookback:
            flags.append(Flag(
                "insulin_timing", df["time"][start], df["time"][end], WARNING,
                {"no_bolus_recorded": 0, "missed_bolus": 1, "low_after_bolus": 0},
                df["glucose"].iloc[start:end + 1].max(),
            ))
    for start, end in runs(is_low(df["glucose"]), df):
        since = df["minutes_since_bolus"][start]
        if not pd.isna(since) and since <= lookback:
            flags.append(Flag(
                "insulin_timing", df["time"][start], df["time"][end], WARNING,
                {"no_bolus_recorded": 0, "missed_bolus": 0, "low_after_bolus": 1},
                df["glucose"].iloc[start:end + 1].min(),
            ))
    return flags


def check_insulin_resistance(series: PatientTimeSeries) -> List[Flag]:
    """Estimates how much 1 unit of insulin lowers glucose (insulin sensitivity
    factor) from correction boluses - boluses with no carbs nearby and no other
    bolus in the next 3 h. Flags corrections that worked far less than usual,
    which is what rising insulin resistance looks like in the data. Needs 3
    corrections in the history before it knows the patient's usual."""
    df, flags = series.df, []
    usual = series.baselines.isf_usual
    if usual is None:
        return []
    for i, j, isf in find_corrections(df):
        if isf < 0.5 * usual:
            flags.append(Flag(
                "insulin_resistance", df["time"][i], df["time"][j], INFO,
                {"no_effect_or_rise": int(isf <= 0)},
                isf,
            ))
    return flags


ALL_CHECKS = [
    check_glucose_range,
    check_time_out_of_range,
    check_fasting_glucose,
    check_postprandial_spikes,
    check_rapid_change,
    check_cardiovascular,
    check_activity,
    check_insulin_timing,
    check_insulin_resistance,
]


def check_name(check) -> str:
    return check.__name__.replace("check_", "")


def available_checks(df: pd.DataFrame) -> list:
    """The checks whose required columns exist (and aren't entirely blank)."""
    return [c for c in ALL_CHECKS if has(df, *REQUIRES[check_name(c)])]


def skipped_checks(df: pd.DataFrame) -> List[str]:
    """Names of the checks that can't run on this data. Report these so a
    missing stream isn't mistaken for "no flags"."""
    return [check_name(c) for c in ALL_CHECKS if c not in available_checks(df)]


def run_all_checks(series: PatientTimeSeries) -> List[Flag]:
    flags = []
    for check in available_checks(series.df):
        flags.extend(check(series))
    # Each flag's duration includes the time its last reading covers
    step = dict(zip(series.df["time"], series.df["step_min"]))
    for f in flags:
        f.step_min = step.get(f.end, STEP_MINUTES)
    return sorted(flags, key=lambda f: f.start)


def compute_composite_score(flags: List[Flag], days: float = 1.0) -> float:
    """0-100 risk score from warning and critical flags per day, squashed so it
    never exceeds 100. Info flags are context (a workout, a resting heart rate
    blip) and don't count. ~25 weighted points a day gives a score of about 40."""
    if days <= 0:
        return 0.0
    points = sum(SEVERITY_WEIGHTS[f.severity] for f in flags if f.severity >= WARNING)
    return round(100 * (1 - np.exp(-points / days / 50)), 1)


def summarize_relationships(series: PatientTimeSeries) -> dict:
    """Correlations behind the project's research questions (heart rate vs
    glucose, activity vs glucose change). NaN when a column is missing."""
    df = series.df

    def corr(a: str, b: str) -> float:
        return df[a].corr(df[b]) if has(df, a, b) else np.nan

    return {
        "hr_vs_glucose": corr("heart_rate", "glucose"),
        "hr_vs_glucose_rate": corr("heart_rate", "glucose_rate"),
        "calories_vs_glucose_rate": corr("calories", "glucose_rate"),
    }


# ---- Live mode -------------------------------------------------------------

# How long after a flag's end later data can still change it: the after-meal
# check looks 2 h past the meal, and activity flags report the hour after.
SETTLE = {"postprandial_spikes": pd.Timedelta(hours=POSTPRANDIAL_HOURS),
          "activity": pd.Timedelta(hours=1)}


def is_final(flag: Flag, now: Optional[pd.Timestamp],
             last_glucose: Optional[pd.Timestamp] = None) -> bool:
    """True once data up to `now` can no longer change this flag: the event has
    ended (plus any look-ahead the check needs), or for a daily flag, the day is
    over. Events are judged against the latest glucose reading, since a row
    without glucose (a carb or bolus entry) says nothing about whether one has
    ended."""
    if now is None:
        return False
    if flag.daily:
        return flag.start.date() < now.date()
    clock = last_glucose if last_glucose is not None else now
    return flag.end + SETTLE.get(flag.check, pd.Timedelta(0)) < clock


class PatientMonitor:
    """Flags one patient's data as it arrives. Call add() with each new reading
    (or a chunk of readings); it returns only flags that are new and final, so
    nothing is ever reported twice. Events still in progress are available from
    ongoing(), and finish() returns whatever is still open when the data stops.
    skipped() lists the checks that can't run on the columns received so far.

    Feeding a whole file in one add() + finish() gives the same flags as batch
    mode. Fed a little at a time, personal baselines are re-learned from all the
    data seen so far at the start of each new day - a brand-new user starts on
    the new-user defaults in Baselines.
    """

    RECENT = pd.Timedelta(days=3)   # context kept before anything that can still change
    # Checks whose personal baseline can shift when it is re-learned, which can
    # stretch an event that was already reported - those aren't reported again
    RESHAPED_BY_BASELINE = {"activity", "cardiovascular"}

    def __init__(self, patient_id: str, baselines: Optional[Baselines] = None):
        self.patient_id = patient_id
        self.learn_baselines = baselines is None   # fixed baselines are mainly for testing
        self.baselines = baselines or Baselines()
        self.now: Optional[pd.Timestamp] = None    # time of the latest reading
        self._last_glucose: Optional[pd.Timestamp] = None  # time of the latest glucose reading
        self._history: List[pd.DataFrame] = []     # everything so far, for re-learning
        self._recent = pd.DataFrame()
        self._bolus_times: List[pd.Timestamp] = []
        self._carb_times: List[pd.Timestamp] = []
        self._first: Optional[pd.Timestamp] = None
        self._open: List[Flag] = []
        self._reported: List[Flag] = []            # recently reported, to avoid repeats

    def add(self, rows: pd.DataFrame) -> List[Flag]:
        rows = normalize_columns(rows)
        missing = REQUIRED_COLUMNS - set(rows.columns)
        if missing:
            raise ValueError(f"Missing required column(s): {', '.join(sorted(missing))}")
        rows = rows.copy()
        rows["time"] = pd.to_datetime(rows["time"])
        rows = rows.sort_values("time")
        if self.now is not None:
            rows = rows[rows["time"] > self.now]   # drop repeats and late arrivals
        if rows.empty:
            return []

        previous, self.now = self.now, rows["time"].iloc[-1]
        previous_glucose = self._last_glucose
        with_glucose = rows.loc[rows["glucose"].notna(), "time"]
        if not with_glucose.empty:
            self._last_glucose = with_glucose.iloc[-1]
        if self._first is None:
            self._first = rows["time"].iloc[0]
        self._history.append(rows)
        if "bolus_volume_delivered" in rows.columns:
            self._bolus_times += list(rows.loc[rows["bolus_volume_delivered"] > 0, "time"])
        if "carb_input" in rows.columns:
            self._carb_times += list(rows.loc[rows["carb_input"] > 0, "time"])
        # Re-check everything that wasn't final last time (events still going,
        # however long they've lasted), with RECENT of context before it
        recent = pd.concat([self._recent, rows]) if not self._recent.empty else rows
        if previous is not None:
            keep_from = min([previous - self.RECENT] + [f.start - self.RECENT for f in self._open])
            recent = recent[recent["time"] >= keep_from]
        self._recent = recent.reset_index(drop=True)

        if self.learn_baselines and (previous is None or self.now.date() != previous.date()):
            history = self.get_history()
            self._history = [history]
            self.baselines = compute_baselines(prepare(history))

        flags = self._check_recent()
        now_final = [is_final(f, self.now, self._last_glucose) for f in flags]
        self._open = [f for f, done in zip(flags, now_final) if not done]
        return self._report([f for f, done in zip(flags, now_final)
                             if done and not is_final(f, previous, previous_glucose)])

    def ongoing(self) -> List[Flag]:
        """Events happening right now (e.g. "high for 25 min so far")."""
        return [f for f in self._open if not f.daily and f.end == self._last_glucose]

    def skipped(self) -> List[str]:
        """Checks that can't run on the columns received so far."""
        if self._recent.empty:
            return [check_name(c) for c in ALL_CHECKS]
        return skipped_checks(self._recent)

    def finish(self) -> List[Flag]:
        """The data has stopped - return the flags that were still open."""
        flags, self._open = self._open, []
        return self._report(flags)

    def get_history(self) -> pd.DataFrame:
        return pd.concat(self._history, ignore_index=True)

    def _report(self, flags: List[Flag]) -> List[Flag]:
        """Drop anything already reported, and remember what goes out."""
        new = []
        for f in flags:
            repeat = any(
                r.check == f.check and r.daily == f.daily and (
                    r.start == f.start or
                    (f.check in self.RESHAPED_BY_BASELINE and r.start <= f.end and f.start <= r.end))
                for r in self._reported)
            if not repeat:
                new.append(f)
        cutoff = self.now - 2 * self.RECENT
        self._reported = [r for r in self._reported if r.end >= cutoff] + new
        return new

    def _check_recent(self) -> List[Flag]:
        window = self._recent
        t0 = window["time"].iloc[0]
        series = PatientTimeSeries(
            self.patient_id,
            prepare(window, last_before(self._bolus_times, t0), last_before(self._carb_times, t0)),
            baselines=self.baselines, history_start=self._first,
            has_bolus=bool(self._bolus_times),
        )
        return run_all_checks(series)


def last_before(times: List[pd.Timestamp], t: pd.Timestamp) -> Optional[pd.Timestamp]:
    i = bisect.bisect_left(times, t)
    return times[i - 1] if i else None


def flag_file(path: Path, live_step: Optional[int] = None) -> Tuple[PatientTimeSeries, List[Flag]]:
    """All flags for one patient file - in one go, or replayed `live_step`
    readings at a time through a PatientMonitor as if it were arriving live."""
    series = PatientTimeSeries.from_csv(path)
    if live_step is None:
        return series, run_all_checks(series)
    raw = normalize_columns(pd.read_csv(path, sep=SEPARATOR))
    raw["time"] = pd.to_datetime(raw["time"])
    raw = raw.sort_values("time").reset_index(drop=True)
    monitor, flags = PatientMonitor(path.stem), []
    for i in range(0, len(raw), live_step):
        flags += monitor.add(raw.iloc[i:i + live_step])
    flags += monitor.finish()
    return series, sorted(flags, key=lambda f: f.start)


def main() -> None:
    parser = argparse.ArgumentParser(description="Flag CGM + wearable data.")
    parser.add_argument("input_dir", nargs="?", type=Path, default=INPUT_DIR)
    parser.add_argument("output_dir", nargs="?", type=Path, default=OUTPUT_DIR)
    parser.add_argument("-i", "--input", type=Path, help="Input CSV directory (overrides input_dir)")
    parser.add_argument("-o", "--output", type=Path, help="Flag CSV directory (overrides output_dir)")
    parser.add_argument("--live", nargs="?", type=int, const=1, metavar="N",
                        help="replay each file as live data, N readings per update (default 1)")
    args = parser.parse_args()
    input_dir = args.input if args.input is not None else args.input_dir
    output_dir = args.output if args.output is not None else args.output_dir

    files = sorted(input_dir.glob("*.csv"))
    if not files:
        print(f"No CSV files found in '{input_dir}'.")
        return

    rows, summary = [], []
    for path in files:
        if args.live:
            print(f"Replaying {path.stem} live, {args.live} reading(s) per update...")
        series, flags = flag_file(path, args.live)
        skipped = skipped_checks(series.df)
        if skipped:
            print(f"{path.stem}: skipped (missing columns): {', '.join(skipped)}")
        for f in flags:
            rows.append({"patient": series.patient_id, "check": f.check,
                         "severity": SEVERITY_NAMES[f.severity], "start": f.start,
                         "end": f.end, "duration_min": f.duration_min, "value": f.value,
                         **f.details})
        counts = pd.Series([f.check for f in flags], dtype=str).value_counts()
        bands = glucose_bands(series.df["glucose"], series.df["step_min"])
        summary.append({
            "patient": series.patient_id,
            "days": round(series.days, 1),
            "score": compute_composite_score(flags, series.days),
            "pct_low": round(bands["low"], 1),
            "pct_in_range": round(bands["in_range"], 1),
            "pct_high": round(bands["high"], 1),
            "critical": sum(f.severity == CRITICAL for f in flags),
            "warning": sum(f.severity == WARNING for f in flags),
            "info": sum(f.severity == INFO for f in flags),
            **{name: int(counts.get(name, 0)) for name in
               (check_name(c) for c in ALL_CHECKS)},
            **{k: round(v, 2) for k, v in summarize_relationships(series).items()},
            "skipped_checks": ",".join(skipped),
        })

    # One CSV per check, so each kind of flag can be loaded on its own
    output_dir.mkdir(parents=True, exist_ok=True)
    common = ["patient", "severity", "start", "end", "duration_min", "value"]
    all_flags = pd.DataFrame(rows)
    for check in ALL_CHECKS:
        name = check_name(check)
        flag_cols = CHECK_COLUMNS[name]
        if all_flags.empty:
            part = pd.DataFrame(columns=common + flag_cols)
        else:
            part = all_flags[all_flags["check"] == name]
            part = part.reindex(columns=common + flag_cols)
            part[flag_cols] = part[flag_cols].fillna(0).astype(int)
        part.to_csv(output_dir / f"{name}.csv", sep=SEPARATOR, index=False)
        print(f"{len(part):6d} flags -> {output_dir / (name + '.csv')}")

    summary = pd.DataFrame(summary)
    summary.to_csv(output_dir / "summary.csv", sep=SEPARATOR, index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 40):
        print()
        print(summary.to_string(index=False))
    print(f"\n{len(rows)} flags total, summary -> {output_dir / 'summary.csv'}")


if __name__ == "__main__":
    main()
