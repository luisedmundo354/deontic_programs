"""Descriptive counts over the selected cases, independent of pagination."""

from collections import Counter
from .dataset import CaseSummary


def case_statistics(cases: list[CaseSummary]) -> dict:
    return {
        "total": len(cases),
        "hard": sum(case.hard for case in cases),
        "reviewed": sum(case.reviewed for case in cases),
        "open_texture": sum(case.classification == "open_texture" for case in cases),
        "outcomes": Counter(case.outcome for case in cases),
        "years": Counter(case.year for case in cases),
    }
