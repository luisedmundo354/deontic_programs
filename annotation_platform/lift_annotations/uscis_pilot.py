"""Administrator pages for the SIJ case preview and source checklist pilot."""

import json
from functools import cache
from pathlib import Path
from typing import Any

from flask import Blueprint, abort, jsonify, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import select
from werkzeug.exceptions import HTTPException

from .admin import require_admin
from .db import get_session
from .uscis_checklist_data import (
    CHECKLIST_STATUS_LABELS, ChecklistCase, evidence_groups, load_checklist, ordered_conclusions,
)
from .uscis_checklist_reviews import (
    NOTE_LIMIT, UscisChecklistReview, require_current_content, review_data, save_checklist_review,
)
from .uscis_checklist_rules import comparison_rows, evaluate_checklist


uscis_pilot = Blueprint("uscis_pilot", __name__, url_prefix="/admin/uscis")
uscis_pilot.before_request(require_admin)
PREVIEW_PATH = Path(__file__).with_name("fixtures") / "uscis_sij_pilot.json"


@cache
def load_preview() -> dict[str, Any]:
    return json.loads(PREVIEW_PATH.read_text(encoding="utf-8"))


@uscis_pilot.get("/")
@uscis_pilot.get("")
def index() -> str:
    return render_template("admin/uscis/index.html", **load_preview())


@uscis_pilot.get("/cases/<case_number>")
def case_detail(case_number: str) -> str:
    preview = load_preview()
    case_record = preview["cases"].get(case_number)
    if case_record is None:
        abort(404)
    return render_template(
        "admin/uscis/case.html", case_number=case_number, case_record=case_record, rules=preview["rules"],
        checklist_available=case_number in load_checklist()["cases"],
    )


@uscis_pilot.get("/rules/<rule_id>")
def rule_detail(rule_id: str) -> str:
    preview = load_preview()
    rule = preview["rules"].get(rule_id)
    if rule is None:
        abort(404)
    reviewed_cases = {
        case_number: next(item for item in case_record["review"]["rule_map"] if item["rule_id"] == rule_id)
        for case_number, case_record in preview["cases"].items()
        if case_record["review"] is not None
    }
    return render_template(
        "admin/uscis/rule.html", rule_id=rule_id, rule=rule, reviewed_cases=reviewed_cases, sources=preview["sources"],
    )


def checklist_case(case_number: str) -> ChecklistCase:
    case = load_checklist()["cases"].get(case_number)
    if case is None:
        abort(404)
    return case


def current_checklist_review(case_number: str, case: ChecklistCase) -> UscisChecklistReview | None:
    review = get_session().get(UscisChecklistReview, (case_number, current_user.id))
    require_current_content(review, case)
    return review


@uscis_pilot.get("/checklists")
def checklists() -> str:
    checklist = load_checklist()
    reviews = {
        review.case_number: review for review in get_session().scalars(
            select(UscisChecklistReview).where(UscisChecklistReview.reviewer_id == current_user.id)
        )
    }
    checklist_rows = []
    for case_number, case in checklist["cases"].items():
        review = reviews.get(case_number)
        stale = review is not None and review.content_hash != case["content_hash"]
        answered = sum(item["status"] != "pending" for item in review_data(review)["element_reviews"].values())
        checklist_rows.append({"case_number": case_number, "answered": answered, "stale": stale})
    evidence_count = sum(not element["routes"] for element in checklist["elements"].values())
    return render_template("admin/uscis/checklists.html", checklist_rows=checklist_rows, evidence_count=evidence_count)


@uscis_pilot.get("/checklists/<case_number>")
def checklist_review(case_number: str) -> str:
    checklist = load_checklist()
    case = checklist_case(case_number)
    saved = review_data(current_checklist_review(case_number, case))
    elements = checklist["elements"]
    conclusions = ordered_conclusions(elements)
    findings = evaluate_checklist(checklist, saved["element_reviews"])
    boot = {
        **saved,
        "content_hash": case["content_hash"],
        "save_url": url_for("uscis_pilot.save_checklist", case_number=case_number),
        "conclusions": [{"element_id": element_id, "routes": elements[element_id]["routes"]} for element_id in conclusions],
        "outcome_elements": checklist["outcome_elements"],
        "status_labels": CHECKLIST_STATUS_LABELS,
    }
    return render_template(
        "admin/uscis/checklist.html", case_number=case_number, narrative=case["narrative"], question=case["question"],
        groups=evidence_groups(checklist), group_titles=checklist["groups"], elements=elements, verdict=findings,
        conclusions=conclusions, authorities=checklist["authorities"], boot=boot, rationale_limit=NOTE_LIMIT,
    )


@uscis_pilot.put("/checklists/<case_number>")
def save_checklist(case_number: str):
    case = checklist_case(case_number)
    return jsonify(save_checklist_review(
        get_session(), case_number, case, current_user.id, load_checklist(), request.get_json(silent=True),
    ))


@uscis_pilot.get("/checklists/<case_number>/comparison")
def checklist_comparison(case_number: str) -> str:
    checklist = load_checklist()
    case = checklist_case(case_number)
    review = current_checklist_review(case_number, case)
    findings, rows = comparison_rows(checklist, case, review_data(review)["element_reviews"])
    disposition_pending = any(
        findings["element_statuses"][element_id] == "pending" for element_id in checklist["outcome_elements"].values()
    )
    return render_template(
        "admin/uscis/checklist_comparison.html", case_number=case_number,
        narrative=case["narrative"], reference=case["prolog_reference"], group_titles=checklist["groups"],
        findings=findings, rows=rows, saved=bool(review and review.element_reviews), status_labels=CHECKLIST_STATUS_LABELS,
        disposition_pending=disposition_pending,
    )


@uscis_pilot.errorhandler(HTTPException)
def checklist_error(error: HTTPException):
    if request.endpoint == "uscis_pilot.save_checklist":
        return jsonify(message=error.description), error.code
    return error
