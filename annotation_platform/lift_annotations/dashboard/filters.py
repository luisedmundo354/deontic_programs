"""One filter definition for the explorer, case navigation and full exports."""

from collections.abc import Mapping
from werkzeug.exceptions import BadRequest

from .dataset import CaseSummary, load_case_catalogue

PAGE_SIZE = 25
OUTCOMES = ("Accepted", "Dismissed", "Remanded")
CLASSIFICATIONS = {"determinate": "Determinate", "open_texture": "Open-texture"}


def available_years() -> list[str]:
    return sorted({case.year for case in load_case_catalogue().values()}, reverse=True)


def case_filters(parameters: Mapping[str, str]) -> dict[str, str]:
    options = {"outcome": OUTCOMES, "class": CLASSIFICATIONS, "year": available_years(),
               "hard": ("true",), "reviewed": ("true", "false")}
    filters = {}
    for key, choices in options.items():
        value = parameters.get(key)
        if value:
            if value not in choices:
                raise BadRequest(f"Invalid {key} filter.")
            filters[key] = value
    query = parameters.get("q", "").strip()
    if len(query) > 200:
        raise BadRequest("Search is limited to 200 characters.")
    if query:
        filters["q"] = query
    return filters


def matching_cases(filters: dict[str, str]) -> list[CaseSummary]:
    query = filters.get("q", "").casefold()
    return [
        case for case in load_case_catalogue().values()
        if ("outcome" not in filters or case.outcome == filters["outcome"])
        and ("year" not in filters or case.year == filters["year"])
        and ("class" not in filters or case.classification == filters["class"])
        and ("hard" not in filters or case.hard)
        and ("reviewed" not in filters or case.reviewed == (filters["reviewed"] == "true"))
        and (not query or query in case.identifier or query in case.case_number.casefold() or query in case.search_text)
    ]
