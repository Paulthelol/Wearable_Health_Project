from typing import List

def check_fasting_glucose(series: PatientTimeSeries) -> List[Flag]:

    raise NotImplementedError


def check_postprandial_spikes(series: PatientTimeSeries) -> List[Flag]:
    raise NotImplementedError


def check_cardiovascular(series: PatientTimeSeries) -> List[Flag]:

    raise NotImplementedError


def check_insulin_resistance(series: PatientTimeSeries) -> List[Flag]:

    raise NotImplementedError

ALL_CHECKS = [
    check_fasting_glucose,
    check_postprandial_spikes,
    check_cardiovascular,
    check_insulin_resistance,
]


def compute_composite_score(flags: List[Flag]) -> float:

    raise NotImplementedError
