"""Rule-based warnings and suggestions for out-of-range or unstable glucose.

These run in code so that they do not depend on the language model. Glucose is
in mg/dL. Values marked PLACEHOLDER are not from the cited sources; have a
clinician review them, and the message wording, before real use.
"""

from datetime import timedelta
from statistics import mean, pstdev

from api.analysis.evidence import EVIDENCE
from api.analysis.models import Suggestion, Warning

SAMPLE_MINUTES = 5          # PLACEHOLDER: expected CGM sampling interval
MIN_COVERAGE = 0.70         # share of the 24 hours needed to screen variability
# Borrowed from the consensus CGM target, which is meant for longer periods
# (about 14 days). Here it is only a demo cutoff for flagging a 24-hour sample.
CV_SCREEN_PERCENT = 36
RAPID_CHANGE_PER_MIN = 2.0  # PLACEHOLDER
BLOCKING_FALL_PER_MIN = 1.0 # PLACEHOLDER: no exercise if falling this fast
# Riddell et al. 2017: 7 and 15 mmol/L. Lower values need extra precautions.
EXERCISE_MIN, EXERCISE_MAX = 126, 270


def cgm_coverage(readings, end):
    """Share of the 24 hours before end that has glucose data.

    Each reading covers the time until the next one, up to one sampling
    interval, so duplicates add nothing and gaps are not counted.
    """

    window = timedelta(hours=24)
    interval = timedelta(minutes=SAMPLE_MINUTES)
    times = sorted({r.time for r in readings if end - window < r.time <= end})

    if not times:
        return 0.0

    covered = sum(
        (min(later - earlier, interval) for earlier, later in zip(times, times[1:])),
        interval,  # the final reading
    )

    return min(covered / window, 1.0)


def cite(text, evidence_id):
    source = EVIDENCE[evidence_id]
    return (f"{text} (Source: {source['title']}, {source['locator']}, "
            f"{source['url']})")


def assess_glucose(readings, flags=()):
    """Return (warnings, suggestions) for the 24 hours up to the latest reading."""

    ordered = sorted(readings, key=lambda r: r.time)
    latest = ordered[-1]
    current = latest.glucose
    start = latest.time - timedelta(hours=24)
    day = [r for r in ordered if r.time > start]
    earlier = [r.glucose for r in day[:-1]]
    warnings, suggestions = [], []
    rate = None

    def warn(severity, message, evidence_id=None):
        if evidence_id:
            message = cite(message, evidence_id)
        warnings.append(Warning(severity=severity, message=message))

    def suggest(category, text, safety_note=None, evidence_id=None):
        if evidence_id:
            text = cite(text, evidence_id)
        suggestions.append(Suggestion(
            category=category, suggestion=text, safety_note=safety_note))

    # Latest reading
    if current < 70:
        level = "very low (below 54 mg/dL)" if current < 54 else "low (below 70 mg/dL)"
        warn("critical", f"Your latest reading is {level}. Follow your care plan "
             "for low glucose now.", "ADA2026-HYPO")
        suggest("low glucose", "Recheck your glucose as your care plan directs and "
                "tell someone nearby.",
                "Get emergency help for confusion, fainting or if you cannot "
                "treat yourself.")
    elif current > 250:
        warn("warning", "Your latest reading is well above range (over 250 mg/dL). "
             "Check your glucose and follow your care plan.", "ADA2026-CGM")
    elif current > 180:
        warn("info", "Your latest reading is above range (over 180 mg/dL).",
             "ADA2026-CGM")
        suggest("high glucose", "Check again later and note recent meals, missed "
                "doses or illness to discuss with your care team.")

    if current > 200:
        suggest("ketones", "If you have symptoms, are ill or may have missed "
                "insulin, check ketones as your care plan directs.",
                "Seek urgent care for vomiting, confusion or high ketones.",
                "ADA2026-KETONES")

    # Earlier in the last 24 hours
    if earlier and min(earlier) < 70:
        warn("warning", f"An earlier reading in the last 24 hours was low "
             f"(lowest: {min(earlier):g} mg/dL).", "ADA2026-HYPO")
        suggest("recent low", "Note when lows happened and contact your care team "
                "about them. Keep low-glucose supplies nearby.")
    if earlier and max(earlier) > 250:
        warn("info", f"An earlier reading in the last 24 hours was over 250 mg/dL "
             f"(highest: {max(earlier):g} mg/dL).", "ADA2026-CGM")

    # Rapid change, measured against a reading about 15 minutes earlier
    window = [
        r for r in day
        if timedelta(minutes=10) <= latest.time - r.time <= timedelta(minutes=20)
    ]
    if window:
        past = min(window, key=lambda r: abs(
            latest.time - r.time - timedelta(minutes=15)))
        minutes = (latest.time - past.time).total_seconds() / 60
        rate = (current - past.glucose) / minutes
        if abs(rate) >= RAPID_CHANGE_PER_MIN:
            direction = "falling" if rate < 0 else "rising"
            warn("warning", f"Your glucose was {direction} quickly at your latest "
                 "reading.")
            suggest("rapid change", "Recheck soon and follow your care plan.",
                    "Keep low-glucose supplies nearby." if rate < 0 else None)

    # Variability screen, only with enough data
    if cgm_coverage(day, latest.time) >= MIN_COVERAGE:
        values = [r.glucose for r in day]
        if mean(values) > 0:
            cv = 100 * pstdev(values) / mean(values)
            if cv > CV_SCREEN_PERCENT:
                warn("info", f"Your glucose varied widely over the last 24 hours "
                     f"(coefficient of variation {cv:.0f}%). The 36% consensus "
                     "target is meant for longer CGM periods, so it is not being "
                     "clinically applied to this 24-hour sample; it only flags "
                     "the pattern for review.", "BATTELINO2019-CV")
                suggest("variability", "Log meals, insulin timing and sleep, and "
                        "review the pattern with your care team.")

    # Exercise only when every check passes. An unknown trend does not pass.
    exercise_ok = (
        EXERCISE_MIN <= current <= EXERCISE_MAX
        and min(r.glucose for r in day) >= 70
        and rate is not None
        # No sharp swing between any two neighboring recent readings.
        and all(
            -BLOCKING_FALL_PER_MIN
            < (new.glucose - old.glucose) / ((new.time - old.time).total_seconds() / 60)
            < RAPID_CHANGE_PER_MIN
            for old, new in zip(day, day[1:])
            if new.time > old.time
            and latest.time - old.time <= timedelta(minutes=20)
        )
        and -BLOCKING_FALL_PER_MIN < rate < RAPID_CHANGE_PER_MIN
        and not any(f.severity == "critical" for f in flags)
    )
    if exercise_ok:
        suggest(
            "exercise",
            "If you feel well and your care plan allows it, consider 10-20 "
            "minutes of easy walking or easy stationary cycling.",
            "Check glucose before, during and after; it can drop during activity "
            "or hours later. Skip this if you have ketones, recently took extra "
            "insulin, or have a complication that limits exercise. Stop if you "
            "feel unwell.",
            "RIDDELL2017-TYPE",
        )

    return warnings, suggestions
