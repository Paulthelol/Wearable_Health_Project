"""
Flag-based analysis of CGM + wearable data.

Each check takes one patient's time series and returns a list of Flags: periods
of time worth pointing out to the user (a low, a missed bolus, a spike after a
meal, ...). Flags have a severity so the dashboard can sort and color them, and
compute_composite_score() rolls them up into one 0-100 number per patient.

Design choices (vs. a plain "outside the average range" rule):
  - Personal ranges use the median and MAD instead of mean/std, so the same
    glucose spikes we are trying to flag don't inflate the "normal" range.
  - An event needs several readings in a row (15 min by default), so one noisy
    CGM reading doesn't create a flag.
  - Glucose rate of change is flagged, not just the level - a fast drop matters
    before glucose actually reaches 70.
  - Streams are read together: high heart rate during exercise is expected and
    not flagged; a low shortly after a bolus is flagged differently than a low
    with no insulin on board.

Not a diagnostic tool - thresholds below are standard reference values used to
point out patterns, not medical advice.

Run on every patient file:  python flagging.py [input_dir] [output_csv]
"""

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import numpy as np
import pandas as pd

# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("datasets/initialData")
OUTPUT_CSV = Path("datasets/processedData/flags/flags.csv")
SEPARATOR = ";"
STEP_MINUTES = 5                 # one reading every 5 minutes

# Glucose ranges in mg/dL - International Consensus on Time in Range (2019)
GLUCOSE_VERY_LOW = 54
GLUCOSE_LOW = 70
GLUCOSE_HIGH = 180
GLUCOSE_VERY_HIGH = 250
MIN_EVENT_READINGS = 3           # 3 x 5 min = 15 min, the consensus CGM event length

FASTING_HOURS = 4                # no carbs for this long = "fasting"
FASTING_TARGET = (80, 130)       # ADA pre-meal target range
POSTPRANDIAL_HOURS = 2           # how long after a meal to look for the peak
POSTPRANDIAL_RISE = 60           # rise above the pre-meal value that counts as a spike

RAPID_RATE = 2.0                 # mg/dL per minute
VERY_RAPID_RATE = 3.0

BOLUS_LOOKBACK_HOURS = 3         # "has the patient bolused in the last 3 hours?"
MAD_K = 3.0                      # how far from a personal baseline counts as unusual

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
    message: str
    value: Optional[float] = None


@dataclass
class PatientTimeSeries:
    patient_id: str
    df: pd.DataFrame

    @classmethod
    def from_csv(cls, path: Path) -> "PatientTimeSeries":
        df = pd.read_csv(path, sep=SEPARATOR)
        return cls(patient_id=path.stem, df=prepare(df))

    @property
    def days(self) -> float:
        return len(self.df) * STEP_MINUTES / (60 * 24)


# ---- Shared helpers --------------------------------------------------------

def prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Sort by time and add the derived columns every check relies on."""
    df = df.copy()
    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time").reset_index(drop=True)

    # A new segment starts wherever readings aren't exactly 5 minutes apart,
    # so events and slopes never stretch across a gap in the data.
    gap = df["time"].diff() != pd.Timedelta(minutes=STEP_MINUTES)
    df["segment"] = gap.cumsum()

    df["glucose_rate"] = rolling_slope(df["glucose"], df["segment"], window=4)
    df["minutes_since_bolus"] = minutes_since(df, df["bolus_volume_delivered"] > 0)
    df["minutes_since_carbs"] = minutes_since(df, df["carb_input"] > 0)
    df["date"] = df["time"].dt.date
    return df


def rolling_slope(series: pd.Series, segment: pd.Series, window: int) -> pd.Series:
    """Line-of-best-fit slope over the last `window` readings, in mg/dL per minute.
    Smoother than a plain difference, so CGM noise doesn't look like a fast change."""
    x = np.arange(window)
    kernel = (x - x.mean()) / np.sum((x - x.mean()) ** 2)
    slopes = np.convolve(series.ffill().to_numpy(float), kernel[::-1], mode="valid")
    out = pd.Series(np.concatenate([np.full(window - 1, np.nan), slopes]), index=series.index)
    # Blank out windows that cross a gap in the data
    out[segment.diff(window - 1) != 0] = np.nan
    return out / STEP_MINUTES


def minutes_since(df: pd.DataFrame, happened: pd.Series) -> pd.Series:
    """Minutes since the most recent row where `happened` was true (NaN if never)."""
    last = df["time"].where(happened).ffill()
    return (df["time"] - last).dt.total_seconds() / 60


def runs(mask: pd.Series, df: pd.DataFrame, min_len: int = MIN_EVENT_READINGS):
    """(start, end) row positions of every stretch where `mask` is true for at
    least `min_len` readings in a row, without crossing a data gap."""
    m = mask.fillna(False).to_numpy(bool)
    if not m.any():
        return []
    seg = df["segment"].to_numpy()
    change = np.r_[True, (m[1:] != m[:-1]) | (seg[1:] != seg[:-1])]
    starts = np.flatnonzero(change)
    ends = np.r_[starts[1:] - 1, len(m) - 1]
    keep = m[starts] & (ends - starts + 1 >= min_len)
    return list(zip(starts[keep], ends[keep]))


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
    return int((end - start + 1) * STEP_MINUTES)


# ---- Checks ----------------------------------------------------------------

def check_glucose_range(series: PatientTimeSeries) -> List[Flag]:
    """Lows (<70, critical <54) and highs (>180, critical >250) lasting 15+ min."""
    df, flags = series.df, []
    for start, end in runs(df["glucose"] < GLUCOSE_LOW, df):
        lowest = df["glucose"].iloc[start:end + 1].min()
        flags.append(Flag(
            "glucose_range", df["time"][start], df["time"][end],
            CRITICAL if lowest < GLUCOSE_VERY_LOW else WARNING,
            f"Low glucose for {duration_minutes(df, start, end)} min (lowest {lowest:.0f} mg/dL)",
            lowest,
        ))
    for start, end in runs(df["glucose"] > GLUCOSE_HIGH, df):
        highest = df["glucose"].iloc[start:end + 1].max()
        flags.append(Flag(
            "glucose_range", df["time"][start], df["time"][end],
            CRITICAL if highest > GLUCOSE_VERY_HIGH else WARNING,
            f"High glucose for {duration_minutes(df, start, end)} min (highest {highest:.0f} mg/dL)",
            highest,
        ))
    return flags


def check_fasting_glucose(series: PatientTimeSeries) -> List[Flag]:
    """Days whose fasting glucose (4+ h since carbs) sits outside 80-130 mg/dL."""
    df = series.df
    fasting = df[df["minutes_since_carbs"] >= FASTING_HOURS * 60]
    daily = fasting.groupby("date")["glucose"].agg(["median", "count"])
    daily = daily[daily["count"] >= 12]          # need at least 1 h of fasting data
    if daily.empty:
        return []
    usual = daily["median"].median()

    flags = []
    low, high = FASTING_TARGET
    for date, row in daily.iterrows():
        if low <= row["median"] <= high:
            continue
        day = df[df["date"] == date]
        direction = "high" if row["median"] > high else "low"
        flags.append(Flag(
            "fasting_glucose", day["time"].iloc[0], day["time"].iloc[-1],
            CRITICAL if row["median"] > GLUCOSE_HIGH or row["median"] < GLUCOSE_LOW else WARNING,
            f"Fasting glucose {direction} on {date}: {row['median']:.0f} mg/dL "
            f"(target {low}-{high}, your usual {usual:.0f})",
            row["median"],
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
        if len(window) < 0.75 * POSTPRANDIAL_HOURS * 60 / STEP_MINUTES:
            continue                              # not enough data after the meal
        peak_pos = i + int(np.nanargmax(window))
        peak, rise = glucose[peak_pos], glucose[peak_pos] - glucose[i]
        if peak <= GLUCOSE_HIGH or rise < POSTPRANDIAL_RISE:
            continue

        near = np.abs(bolus_times - t0) <= np.timedelta64(30, "m")
        note = "" if near.any() else "; no bolus within 30 min of the meal"
        flags.append(Flag(
            "postprandial_spikes", df["time"][i], df["time"][peak_pos],
            CRITICAL if peak > GLUCOSE_VERY_HIGH else WARNING,
            f"Glucose rose {rise:.0f} mg/dL to {peak:.0f} after "
            f"{df['carb_input'][i]:.0f} g carbs{note}",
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
        for start, end in runs(mask, df, min_len=2):
            part = rate.iloc[start:end + 1]
            fastest = part.min() if direction == "falling" else part.max()
            very_fast = abs(fastest) > VERY_RAPID_RATE
            if direction == "falling":
                heading_low = df["glucose"][end] < 100
                severity = CRITICAL if very_fast or heading_low else WARNING
            else:
                severity = WARNING if very_fast else INFO
            flags.append(Flag(
                "rapid_change", df["time"][start], df["time"][end], severity,
                f"Glucose {direction} fast: {fastest:+.1f} mg/dL per min "
                f"(now {df['glucose'][end]:.0f} mg/dL)",
                fastest,
            ))
    return flags


def check_cardiovascular(series: PatientTimeSeries) -> List[Flag]:
    """Heart rate well above the patient's own resting baseline while not moving.
    Raised to a warning when it happens during a low (a common hypo symptom)."""
    df, flags = series.df, []
    resting = df["steps"] == 0
    if resting.sum() < 100:
        return []
    usual, _, upper = robust_range(df.loc[resting, "heart_rate"])

    for start, end in runs(resting & (df["heart_rate"] > upper), df):
        part = df.iloc[start:end + 1]
        during_low = (part["glucose"] < GLUCOSE_LOW).any()
        reason = " during low glucose - possible hypo response" if during_low else ""
        flags.append(Flag(
            "cardiovascular", df["time"][start], df["time"][end],
            WARNING if during_low else INFO,
            f"Resting heart rate {part['heart_rate'].max():.0f} bpm "
            f"(your usual {usual:.0f}){reason}",
            part["heart_rate"].max(),
        ))
    return flags


def check_activity(series: PatientTimeSeries) -> List[Flag]:
    """High-activity stretches (calories burned above the personal range). Raised to
    a warning when insulin was given in the last 3 h and glucose is falling -
    exercise plus insulin on board is the classic setup for a low."""
    df, flags = series.df, []
    _, _, upper = robust_range(df["calories"])

    # 30 min minimum - short bursts (walking to a meeting) aren't worth a flag
    for start, end in runs(df["calories"] > upper, df, min_len=6):
        part = df.iloc[start:end + 1]
        recent_bolus = part["minutes_since_bolus"].iloc[0] <= BOLUS_LOOKBACK_HOURS * 60
        falling = part["glucose_rate"].mean() < -1 or part["glucose"].iloc[-1] < 100
        risky = recent_bolus and falling
        flags.append(Flag(
            "activity", df["time"][start], df["time"][end],
            WARNING if risky else INFO,
            f"High activity for {duration_minutes(df, start, end)} min "
            f"({part['calories'].sum():.0f} kcal)"
            + ("; recent bolus and glucose dropping - low risk" if risky else ""),
            part["calories"].sum(),
        ))

    # Whole days that were unusually active or inactive (full days only)
    daily = df.groupby("date")["calories"].agg(["sum", "count"])
    daily = daily[daily["count"] >= 0.8 * 24 * 60 / STEP_MINUTES]
    if len(daily) >= 5:
        usual, low, high = robust_range(daily["sum"], k=2.0)
        for date, row in daily.iterrows():
            if low <= row["sum"] <= high:
                continue
            day = df[df["date"] == date]
            word = "Low" if row["sum"] < low else "High"
            flags.append(Flag(
                "activity", day["time"].iloc[0], day["time"].iloc[-1], INFO,
                f"{word} activity day: {row['sum']:.0f} kcal (your usual {usual:.0f})",
                row["sum"],
            ))
    return flags


def check_insulin_timing(series: PatientTimeSeries) -> List[Flag]:
    """The proposal's "bolus in the last 3 hours" check, applied where it matters:
    a high with no bolus in the last 3 h (possibly missed), and a low within 3 h
    of a bolus (possibly too much)."""
    df, flags = series.df, []
    if not (df["bolus_volume_delivered"] > 0).any():
        return [Flag("insulin_timing", df["time"].iloc[0], df["time"].iloc[-1], INFO,
                     "No bolus insulin recorded for this patient - insulin checks skipped")]

    lookback = BOLUS_LOOKBACK_HOURS * 60
    # Can't say "no bolus in the last 3 h" until there are 3 h of history to look at
    history_starts = df["time"].iloc[0] + pd.Timedelta(minutes=lookback)
    for start, end in runs(df["glucose"] > GLUCOSE_HIGH, df, min_len=6):
        since = df["minutes_since_bolus"][start]
        if df["time"][start] < history_starts:
            continue
        if pd.isna(since) or since > lookback:
            flags.append(Flag(
                "insulin_timing", df["time"][start], df["time"][end], WARNING,
                f"High glucose for {duration_minutes(df, start, end)} min with no bolus "
                f"in the previous {BOLUS_LOOKBACK_HOURS} h - possible missed or late bolus",
                df["glucose"].iloc[start:end + 1].max(),
            ))
    for start, end in runs(df["glucose"] < GLUCOSE_LOW, df):
        since = df["minutes_since_bolus"][start]
        if not pd.isna(since) and since <= lookback:
            flags.append(Flag(
                "insulin_timing", df["time"][start], df["time"][end], WARNING,
                f"Low glucose {since:.0f} min after a bolus - dose may have been too large",
                df["glucose"].iloc[start:end + 1].min(),
            ))
    return flags


def check_insulin_resistance(series: PatientTimeSeries) -> List[Flag]:
    """Estimates how much 1 unit of insulin lowers glucose (insulin sensitivity
    factor) from correction boluses - boluses with no carbs nearby and no other
    bolus in the next 3 h. Flags corrections that worked far less than usual,
    which is what rising insulin resistance looks like in the data."""
    df = series.df
    times = df["time"].to_numpy()
    glucose = df["glucose"].to_numpy(float)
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
        if j >= len(times) or times[j] - (t0 + three_h) > np.timedelta64(10, "m"):
            continue                              # no reading ~3 h later
        corrections.append((i, j, (glucose[i] - glucose[j]) / units))

    if len(corrections) < 3:
        return []
    usual = float(np.median([isf for _, _, isf in corrections]))
    if usual <= 0:
        return []

    flags = []
    for i, j, isf in corrections:
        if isf < 0.5 * usual:
            effect = (f"lowered glucose only {isf:.0f} mg/dL per unit" if isf > 0
                      else f"was followed by glucose rising {-isf * df['bolus_volume_delivered'][i]:.0f} mg/dL")
            flags.append(Flag(
                "insulin_resistance", df["time"][i], df["time"][j], INFO,
                f"Correction bolus {effect} (your usual: {usual:.0f} mg/dL per unit) "
                f"- insulin worked less than usual",
                isf,
            ))
    return flags


ALL_CHECKS = [
    check_glucose_range,
    check_fasting_glucose,
    check_postprandial_spikes,
    check_rapid_change,
    check_cardiovascular,
    check_activity,
    check_insulin_timing,
    check_insulin_resistance,
]


def run_all_checks(series: PatientTimeSeries) -> List[Flag]:
    flags = []
    for check in ALL_CHECKS:
        flags.extend(check(series))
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
    glucose, activity vs glucose change)."""
    df = series.df
    return {
        "hr_vs_glucose": df["heart_rate"].corr(df["glucose"]),
        "hr_vs_glucose_rate": df["heart_rate"].corr(df["glucose_rate"]),
        "calories_vs_glucose_rate": df["calories"].corr(df["glucose_rate"]),
    }


def main() -> None:
    input_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else INPUT_DIR
    output_csv = Path(sys.argv[2]) if len(sys.argv) > 2 else OUTPUT_CSV

    files = sorted(input_dir.glob("*.csv"))
    if not files:
        print(f"No CSV files found in '{input_dir}'.")
        return

    rows, summary = [], []
    for path in files:
        series = PatientTimeSeries.from_csv(path)
        flags = run_all_checks(series)
        for f in flags:
            rows.append({"patient": series.patient_id, "check": f.check,
                         "severity": SEVERITY_NAMES[f.severity], "start": f.start,
                         "end": f.end, "value": f.value, "message": f.message})
        counts = pd.Series([f.check for f in flags], dtype=str).value_counts()
        summary.append({
            "patient": series.patient_id,
            "days": round(series.days, 1),
            "score": compute_composite_score(flags, series.days),
            "critical": sum(f.severity == CRITICAL for f in flags),
            "warning": sum(f.severity == WARNING for f in flags),
            "info": sum(f.severity == INFO for f in flags),
            **{name: int(counts.get(name, 0)) for name in
               (c.__name__.replace("check_", "") for c in ALL_CHECKS)},
            **{k: round(v, 2) for k, v in summarize_relationships(series).items()},
        })

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(output_csv, sep=SEPARATOR, index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print(pd.DataFrame(summary).to_string(index=False))
    print(f"\n{len(rows)} flags written to {output_csv}")


if __name__ == "__main__":
    main()
