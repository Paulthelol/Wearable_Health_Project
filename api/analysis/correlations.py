"""Associations between activity indicators and the glucose change that follows.

Assumes steps and calories are amounts per reading interval, not running daily
totals. Values marked PLACEHOLDER are starting points to tune.
"""

from datetime import timedelta
from statistics import correlation, mean

from api.analysis.models import Observation

BLOCK = timedelta(minutes=30)
MIN_READINGS_PER_BLOCK = 3  # PLACEHOLDER
MIN_PAIRS = 24              # PLACEHOLDER
MIN_STRENGTH = 0.3          # PLACEHOLDER

# field: (label, how to combine readings within a block)
INDICATORS = {
    "heart_rate": ("heart rate", mean),
    "steps": ("step count", sum),
    "calories": ("calories burned", sum),
}


def ranks(values):
    """Average ranks, so that ties and outliers are handled (Spearman)."""

    order = sorted(values)
    return [order.index(v) + (order.count(v) + 1) / 2 for v in values]


def activity_correlations(readings):
    """Compare each 30-minute block's activity with the next glucose change."""

    if not readings:
        return []

    start = min(r.time for r in readings)
    blocks = {}
    for r in readings:
        blocks.setdefault((r.time - start) // BLOCK, []).append(r)
    blocks = {
        k: v for k, v in blocks.items() if len(v) >= MIN_READINGS_PER_BLOCK
    }

    results = []
    for field, (label, combine) in INDICATORS.items():
        activity, change = [], []
        for k, block in sorted(blocks.items()):
            values = [getattr(r, field) for r in block]
            if k + 1 not in blocks or any(v is None for v in values):
                continue
            activity.append(combine(values))
            change.append(
                mean(r.glucose for r in blocks[k + 1])
                - mean(r.glucose for r in block)
            )

        # A correlation is undefined if either series never changes.
        if len(activity) < MIN_PAIRS or len(set(activity)) < 2 or len(set(change)) < 2:
            continue

        r_value = correlation(ranks(activity), ranks(change))
        if abs(r_value) < MIN_STRENGTH:
            finding = f"No clear link was found between {label} and"
        else:
            direction = "falls or smaller rises" if r_value < 0 else "rises or smaller falls"
            finding = f"Higher {label} tended to be followed by glucose {direction} in"

        ending = (
            " the glucose change that followed"
            if abs(r_value) < MIN_STRENGTH else " the next 30 minutes"
        )
        results.append(Observation(
            category="activity correlation",
            severity="info",
            description=(
                f"{finding}{ending} (rank correlation {r_value:.2f}, "
                f"{len(activity)} paired periods). This does not show cause; "
                "meals, insulin and time of day were not accounted for."
            ),
        ))

    return results
