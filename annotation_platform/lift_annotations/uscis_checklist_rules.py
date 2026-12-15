"""Apply the reviewed conjunctive and alternative routes to saved evidence."""

from collections.abc import Collection, Mapping
from typing import TypedDict

from .uscis_checklist_data import ChecklistCase, ChecklistData, ChecklistStatus, ElementReview, ordered_conclusions


class ChecklistFindings(TypedDict):
    element_statuses: dict[str, ChecklistStatus]
    route_statuses: dict[str, dict[str, ChecklistStatus]]
    supported_dispositions: list[str]


def evaluate_checklist(checklist: ChecklistData, reviews: Mapping[str, ElementReview]) -> ChecklistFindings:
    elements = checklist["elements"]
    statuses: dict[str, ChecklistStatus] = {
        element_id: reviews[element_id]["status"] if element_id in reviews else "pending"
        for element_id, element in elements.items() if not element["routes"]
    }
    conclusions = {}
    for element_id in ordered_conclusions(elements):
        route_statuses = {
            route_id: evaluate_route(premises, statuses)
            for route_id, premises in elements[element_id]["routes"].items()
        }
        conclusions[element_id] = route_statuses
        statuses[element_id] = evaluate_alternatives(route_statuses.values())
    return {
        "element_statuses": statuses,
        "route_statuses": conclusions,
        "supported_dispositions": [
            disposition for disposition, element_id in checklist["outcome_elements"].items()
            if statuses[element_id] == "supported"
        ],
    }


def evaluate_route(premises: list[str], statuses: Mapping[str, ChecklistStatus]) -> ChecklistStatus:
    # A leading ! requires affirmative contradiction of the referenced element.
    opposites: dict[ChecklistStatus, ChecklistStatus] = {"supported": "contradicted", "contradicted": "supported"}
    findings = []
    for premise in premises:
        status = statuses[premise.removeprefix("!")]
        findings.append(opposites.get(status, status) if premise.startswith("!") else status)
    if "contradicted" in findings:
        return "contradicted"
    if all(finding == "supported" for finding in findings):
        return "supported"
    return "pending" if "pending" in findings else "insufficient_evidence"


def evaluate_alternatives(route_statuses: Collection[ChecklistStatus]) -> ChecklistStatus:
    if "supported" in route_statuses:
        return "supported"
    if all(status == "contradicted" for status in route_statuses):
        return "contradicted"
    return "pending" if "pending" in route_statuses else "insufficient_evidence"


def comparison_rows(
    checklist: ChecklistData, case: ChecklistCase, reviews: Mapping[str, ElementReview],
) -> tuple[ChecklistFindings, list[dict]]:
    findings = evaluate_checklist(checklist, reviews)
    reviewer_statuses = findings["element_statuses"]
    program_elements = case["prolog_reference"]["elements"]
    program_statuses = {
        element_id: "insufficient_evidence" if item["evidence_status"] == "unresolved" else item["evidence_status"]
        for element_id, item in program_elements.items()
    }
    rows = []
    for element_id, element in checklist["elements"].items():
        reviewer_status = reviewer_statuses[element_id]
        program_status = program_statuses[element_id]
        difference = ""
        if reviewer_status not in ("pending", program_status):
            if element["routes"]:
                same_prerequisites = all(
                    reviewer_statuses[premise.removeprefix("!")] == program_statuses[premise.removeprefix("!")]
                    for route in element["routes"].values() for premise in route
                )
                difference = "Check rule application" if same_prerequisites else "Different prerequisite judgments"
            elif program_status == "insufficient_evidence":
                difference = "Additional reviewer evidence"
            elif reviewer_status == "insufficient_evidence":
                difference = "Program finding lacks reviewer support"
            else:
                difference = "Opposed judgments"
        rows.append({
            "element_id": element_id,
            "element": element,
            "reviewer_status": reviewer_status,
            "program_status": program_status,
            "difference": difference,
            "reviewer_evidence": reviews.get(element_id),
            "program_evidence": program_elements[element_id].get("source_evidence"),
        })
    return findings, rows
