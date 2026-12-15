"""Import the reviewed text pairs and assign them to one active administrator."""

import json
from pathlib import Path
import re
from typing import TypedDict, cast
from urllib.parse import unquote, urlparse

import click
from flask.cli import with_appcontext
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from .admin_actions import AdminError, assign_items, change_assignment
from .db import get_session
from .models import Assignment, Document, ReviewItem, User
from .preparation.package import fields, package_hash
from .review_batches import INFERENCE_BATCH, PROLOG_BATCH, ReviewBatch
from .review_presentation import CaseReviewContext, USCIS_FACT_SUPPORT


PACKAGE_PATH = Path(__file__).with_name("fixtures") / "uscis_received_fact_review.json"
INFERENCE_PACKAGE_PATH = PACKAGE_PATH.with_name("uscis_inference_fact_review.json")
SOURCE_LABEL = "Received DeonticBench release"
CASE_COUNT = 30


class CaseReviewItem(TypedDict):
    case_id: str
    case_number: str
    source_text: str
    representation_text: str
    review_context: CaseReviewContext
    content_hash: str


def _validate_text(value: object, label: str) -> None:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"Missing or invalid text for {label}.")
    value.encode("utf-8")


def validate_review_package(package: object) -> tuple[ReviewBatch, list[CaseReviewItem]]:
    fields(package, "batch_key title archive_sha256 cases content_hash", "received USCIS review package")
    batch = next((item for item in (PROLOG_BATCH, INFERENCE_BATCH) if package["batch_key"] == item.key), None)
    if (batch is None or package["title"] != batch.title
            or not isinstance(package["archive_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", package["archive_sha256"])
            or package_hash(package) != package["content_hash"]):
        raise ValueError("The received USCIS review package identity or hash is invalid.")
    cases = package["cases"]
    if not isinstance(cases, list) or len(cases) != CASE_COUNT:
        raise ValueError(f"The USCIS review package must have {CASE_COUNT} cases.")
    case_ids: set[str] = set()
    case_numbers: set[str] = set()
    for case in cases:
        fields(case, "case_id case_number source_text representation_text review_context content_hash", "case review")
        case_id, case_number = case["case_id"], case["case_number"]
        if (not isinstance(case_id, str) or not re.fullmatch(r"uscis_[0-9a-f]{8}", case_id)
                or not isinstance(case_number, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,32}", case_number)
                or case_id in case_ids or case_number in case_numbers):
            raise ValueError("Invalid or duplicate received case identity.")
        case_ids.add(case_id)
        case_numbers.add(case_number)
        for key in ("source_text", "representation_text"):
            _validate_text(case[key], f"{case_number} {key}")
        context = case["review_context"]
        fields(context, batch.context_fields, "case context")
        for key, value in context.items():
            _validate_text(value, f"{case_number} {key}")
        if batch == INFERENCE_BATCH:
            url = urlparse(context["decision_url"])
            if (url.scheme != "https" or url.netloc != "www.uscis.gov"
                    or not url.path.startswith("/sites/default/files/err/")
                    or Path(unquote(url.path)).name.lower() != f"{case_number.lower()}.pdf"):
                raise ValueError(f"Invalid official decision link for {case_number}.")
        if package_hash(case) != case["content_hash"]:
            raise ValueError(f"Content hash does not match the review text for {case_number}.")
    return batch, cast(list[CaseReviewItem], cases)


def _existing_assignments(session: Session, batch: ReviewBatch, document: Document,
                          cases: list[CaseReviewItem], reviewer: User) -> list[str]:
    if (document.review_type != USCIS_FACT_SUPPORT or document.title != batch.title
            or document.source_label != SOURCE_LABEL):
        raise ValueError("The existing review document conflicts with the received batch.")
    items = list(session.scalars(select(ReviewItem).where(ReviewItem.document_id == document.id)
                                 .order_by(ReviewItem.position, ReviewItem.id)
                                 .options(undefer(ReviewItem.review_context))))
    if len(items) != len(cases):
        raise ValueError("The existing review document has a different set of cases.")
    for position, (item, case) in enumerate(zip(items, cases, strict=True)):
        if (item.id != batch.identifier(case["case_id"]) or item.position != position
                or item.title != case["case_number"] or item.content_hash != case["content_hash"]
                or item.source_text != case["source_text"] or item.representation_text != case["representation_text"]
                or item.review_context != case["review_context"]):
            raise ValueError(f"Existing review content conflicts with {case['case_number']}.")
    assignments = dict(session.execute(select(Assignment.item_id, Assignment.id).where(
        Assignment.item_id.in_([item.id for item in items]), Assignment.user_id == reviewer.id,
    )).all())
    if len(assignments) != len(items):
        raise ValueError("The existing batch belongs to a different reviewer or has incomplete assignments.")
    return [assignments[item.id] for item in items]


def _superseded_assignments(session: Session, cases: list[CaseReviewItem], reviewer: User) -> list[str]:
    document = session.get(Document, PROLOG_BATCH.identifier())
    if document is None:
        return []
    if document.review_type != USCIS_FACT_SUPPORT or document.title != PROLOG_BATCH.title:
        raise ValueError("The prior USCIS review document does not match the expected batch.")
    previous = session.execute(select(ReviewItem.id, ReviewItem.title).where(
        ReviewItem.document_id == document.id,
    ).order_by(ReviewItem.position)).all()
    if [tuple(item) for item in previous] != [(PROLOG_BATCH.identifier(case["case_id"]), case["case_number"]) for case in cases]:
        raise ValueError("The new inference review must use the same sample as the prior batch.")
    return list(session.scalars(select(Assignment.id).join(ReviewItem).where(
        ReviewItem.document_id == document.id, Assignment.user_id == reviewer.id, Assignment.status != "withdrawn",
    ).order_by(Assignment.id)))


def import_uscis_fact_review(session: Session, package: object, username: str, *, apply: bool) -> dict:
    batch, cases = validate_review_package(package)
    if apply:
        session.execute(select(func.pg_advisory_xact_lock(func.hashtext(PROLOG_BATCH.key))))
    query = select(User).where(User.username == username, User.role == "admin", User.active.is_(True))
    reviewer = session.scalar(query.with_for_update(read=True) if apply else query)
    if reviewer is None:
        raise ValueError("Select the existing active administrator who will review this batch.")
    document_id = batch.identifier()
    document = session.get(Document, document_id)
    result = {"reviewer": reviewer.username, "document_id": document_id, "cases": len(cases)}
    if document:
        assignments = _existing_assignments(session, batch, document, cases, reviewer)
        return {**result, "status": "already_imported", "assignments": len(assignments),
                "first_assignment_id": assignments[0]}
    previous_assignments = _superseded_assignments(session, cases, reviewer) if batch == INFERENCE_BATCH else []
    if not apply:
        return {**result, "status": "ready", "assignments_to_create": len(cases),
                "first_case_number": cases[0]["case_number"], "assignments_to_withdraw": len(previous_assignments)}

    last_position = session.scalar(select(func.max(Document.position)))
    session.add(Document(id=document_id, title=batch.title, source_label=SOURCE_LABEL,
                         position=(last_position + 1 if last_position is not None else 0),
                         review_type=USCIS_FACT_SUPPORT))
    session.flush()
    for position, case in enumerate(cases):
        session.add(ReviewItem(
            id=batch.identifier(case["case_id"]), document_id=document_id, title=case["case_number"],
            position=position, source_text=case["source_text"], representation_text=case["representation_text"],
            content_hash=case["content_hash"], review_context=case["review_context"],
            language="Prolog" if batch == PROLOG_BATCH else "",
        ))
    session.flush()
    created = assign_items(session, None, [], document_id, [reviewer.id], 1)
    if created != len(cases):
        raise ValueError("The batch did not receive exactly one assignment per case.")
    for assignment_id in previous_assignments:
        change_assignment(session, reviewer, assignment_id, "withdraw")
    first_assignment_id = session.scalar(select(Assignment.id).where(
        Assignment.item_id == batch.identifier(cases[0]["case_id"]), Assignment.user_id == reviewer.id,
    ))
    result.update(status="imported", assignments=created, first_assignment_id=first_assignment_id)
    if previous_assignments:
        result["withdrawn_previous_assignments"] = len(previous_assignments)
    return result


@click.command("import-uscis-fact-review")
@click.option("--package", type=click.Path(dir_okay=False, path_type=Path), default=INFERENCE_PACKAGE_PATH, show_default=True)
@click.option("--reviewer", required=True, help="Existing active administrator username.")
@click.option("--apply", is_flag=True, help="Create the reviewed batch in one transaction.")
@with_appcontext
def import_uscis_fact_review_command(package: Path, reviewer: str, apply: bool) -> None:
    session = get_session()
    try:
        with package.open(encoding="utf-8") as source:
            data = json.load(source)
        if not apply:
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        result = import_uscis_fact_review(session, data, reviewer, apply=apply)
        if apply:
            session.commit()
        else:
            session.rollback()
    except (OSError, ValueError, AdminError, IntegrityError) as error:
        session.rollback()
        message = "The received USCIS review import conflicted with an existing record." if isinstance(
            error, IntegrityError
        ) else str(error)
        raise click.ClickException(message) from error
    click.echo(json.dumps(result, ensure_ascii=False))
