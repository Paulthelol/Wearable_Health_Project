"""Write synthetic request bodies for the demo. Not real patient data.

Usage: python sample_scenarios.py   (creates ./sample_data/*.json)
"""

import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

COUNT = 288  # 24 hours at one reading every 5 minutes


def wave(center, size, period=36):
    """A gentle repeating glucose pattern."""

    return [
        center + size * math.sin(2 * math.pi * i / period) for i in range(COUNT)
    ]


def ending(base, tail):
    """Replace the most recent readings with the given values."""

    return base[: COUNT - len(tail)] + tail


def build(glucose, steps=None, seed=1):
    rng = random.Random(seed)
    # Activity changes every 30 minutes.
    if steps is None:
        blocks = [rng.randint(0, 400) for _ in range(COUNT // 6)]
        steps = [blocks[i // 6] for i in range(COUNT)]

    end = datetime.now().replace(second=0, microsecond=0)

    return {
        "readings": [
            {
                "time": (end - timedelta(minutes=5 * (COUNT - 1 - i))).isoformat(),
                "glucose": round(value, 1),
                "heart_rate": round(65 + steps[i] / 10 + rng.uniform(-3, 3)),
                "steps": steps[i],
                "calories": round(6 + steps[i] * 0.05 + rng.uniform(-1, 1), 1),
            }
            for i, value in enumerate(glucose)
        ],
        "flags": [],
        "ongoing": [],
    }


def activity_scenario():
    """Glucose falls after busier periods and rises after quieter ones."""

    rng = random.Random(7)
    blocks = [rng.randint(0, 500) for _ in range(COUNT // 6)]
    steps = [blocks[i // 6] for i in range(COUNT)]
    value, glucose = 150.0, []

    for count in steps:
        glucose.append(value)
        # The pull toward 150 keeps the series in a plausible range.
        value += (250 - count) / 100 + (150 - value) * 0.03

    return build(glucose, steps)


def scenarios():
    return {
        # In range, below the exercise range
        "stable": build(wave(110, 5)),
        "exercise_eligible": build(wave(150, 5)),
        # Falls 5 mg/dL per reading to 62
        "low": build(ending(wave(115, 3), list(range(112, 61, -5)))),
        # Climbs gradually to 290
        "high": build(ending(wave(180, 3), list(range(182, 291, 4)))),
        # Falls 15 mg/dL per reading
        "rapid_fall": build(ending(wave(190, 2), [175, 160, 145, 130])),
        "variable": build(wave(150, 78, period=72)),
        "activity_link": activity_scenario(),
    }


if __name__ == "__main__":
    folder = Path("sample")
    folder.mkdir(exist_ok=True)

    for name, body in scenarios().items():
        path = folder / f"{name}.json"
        path.write_text(json.dumps(body, indent=2))
        print(f"Wrote {path}")
