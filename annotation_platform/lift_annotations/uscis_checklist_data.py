"""The read-only SIJ case inputs and shared checklist from the verified pilot."""

from functools import cache
import json
from pathlib import Path
from typing import Literal, TypedDict


CHECKLIST_PATH = Path(__file__).with_name("fixtures") / "uscis_sij_checklist.json"
ChecklistStatus = Literal["pending", "supported", "contradicted", "insufficient_evidence"]
CHECKLIST_STATUS_LABELS = {
    "pending": "Pending",
    "supported": "Supported",
    "contradicted": "Contradicted",
    "insufficient_evidence": "Insufficient evidence",
    "conflict": "Conflicting proofs",
}


class PassageSelection(TypedDict):
    start_offset: int
    end_offset: int


class ElementReview(TypedDict):
    status: ChecklistStatus
    passages: list[PassageSelection]
    rationale: str


class AuthorityCitation(TypedDict):
    authority_source_id: str
    authority_provision: str


class RuleElement(TypedDict):
    question: str
    rule_group_id: str
    review_method: Literal["evidence", "judgment", "calculated", "derived"]
    authorities: list[AuthorityCitation]
    routes: dict[str, list[str]]


class ChecklistCase(TypedDict):
    narrative: str
    question: str
    content_hash: str
    prolog_reference: dict


class ChecklistData(TypedDict):
    cases: dict[str, ChecklistCase]
    elements: dict[str, RuleElement]
    groups: dict[str, str]
    authorities: dict[str, dict[str, str]]
    outcome_elements: dict[str, str]


@cache
def load_checklist() -> ChecklistData:
    return json.loads(CHECKLIST_PATH.read_text(encoding="utf-8"))


def evidence_groups(checklist: ChecklistData) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for element_id, element in checklist["elements"].items():
        if not element["routes"]:
            groups.setdefault(element["rule_group_id"], []).append(element_id)
    return groups


def ordered_conclusions(elements: dict[str, RuleElement]) -> list[str]:
    @cache
    def prerequisite_depth(element_id: str) -> int:
        prerequisites = [premise.removeprefix("!") for route in elements[element_id]["routes"].values() for premise in route]
        return 1 + max(prerequisite_depth(premise) for premise in prerequisites) if prerequisites else 0

    return sorted(
        (element_id for element_id, element in elements.items() if element["routes"]),
        key=prerequisite_depth,
    )
