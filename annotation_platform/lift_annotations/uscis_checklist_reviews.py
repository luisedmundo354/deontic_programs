"""One private checklist review per case and administrator."""

from typing import TypedDict, cast

from flask import abort
from sqlalchemy import CheckConstraint, ForeignKey, Integer, JSON, String
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from .models import Base
from .review_validation import bounded_string
from .uscis_checklist_data import ChecklistCase, ChecklistData, ChecklistStatus, ElementReview, PassageSelection


NOTE_LIMIT = 2000
REVIEW_STATUSES = ("pending", "supported", "contradicted", "insufficient_evidence")


class UscisChecklistReview(Base):
    __tablename__ = "uscis_checklist_reviews"
    __table_args__ = (CheckConstraint("revision >= 0", name="uscis_checklist_revision"),)

    case_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    element_reviews: Mapped[dict[str, ElementReview]] = mapped_column(JSON, default=dict)


class SavedChecklistReview(TypedDict):
    revision: int
    element_reviews: dict[str, ElementReview]


def review_data(review: UscisChecklistReview | None) -> SavedChecklistReview:
    return {
        "revision": review.revision if review else 0,
        "element_reviews": review.element_reviews if review else {},
    }


def require_current_content(review: UscisChecklistReview | None, case: ChecklistCase) -> None:
    if review is not None and review.content_hash != case["content_hash"]:
        abort(409, description="The case or checklist changed after this review was saved.")


def validate_passage_selections(value: object, narrative: str, question: str) -> list[PassageSelection]:
    if not isinstance(value, list):
        abort(400, description="The selected passages are invalid.")
    passages = []
    seen = set()
    for passage in value:
        if not isinstance(passage, dict):
            abort(400, description="A selected passage is invalid.")
        start_offset, end_offset = passage.get("start_offset"), passage.get("end_offset")
        if (
            type(start_offset) is not int or type(end_offset) is not int
            or not 0 <= start_offset < end_offset <= len(narrative)
            or not narrative[start_offset:end_offset].strip()
        ):
            abort(400, description=f"Select text from the narrative for “{question}”")
        span = (start_offset, end_offset)
        if span in seen:
            abort(400, description=f"Remove repeated evidence for “{question}”")
        seen.add(span)
        passages.append(PassageSelection(start_offset=start_offset, end_offset=end_offset))
    return passages


def validate_element_reviews(
    raw_reviews: object, case: ChecklistCase, checklist: ChecklistData,
) -> dict[str, ElementReview]:
    if not isinstance(raw_reviews, dict):
        abort(400, description="Expected one judgment per reviewed element.")
    reviews = {}
    for element_id, raw_review in raw_reviews.items():
        element = checklist["elements"].get(element_id)
        if element is None or element["routes"] or not isinstance(raw_review, dict):
            abort(400, description="Judgments apply to evidence elements in this checklist.")
        status = raw_review.get("status")
        if status not in REVIEW_STATUSES:
            abort(400, description="Choose a checklist judgment.")
        question = element["question"]
        passages = validate_passage_selections(raw_review.get("passages"), case["narrative"], question)
        if status in ("supported", "contradicted") and not passages:
            abort(400, description=f"Select evidence for “{question}”")
        rationale = bounded_string(raw_review.get("rationale", ""), NOTE_LIMIT, "Rationales must be at most 2,000 characters.")
        if status != "pending" or passages or rationale.strip():
            reviews[element_id] = ElementReview(status=cast(ChecklistStatus, status), passages=passages, rationale=rationale)
    return reviews


def save_checklist_review(
    session: Session, case_number: str, case: ChecklistCase, reviewer_id: str,
    checklist: ChecklistData, payload: object,
) -> SavedChecklistReview:
    if not isinstance(payload, dict):
        abort(400, description="Expected a checklist review.")
    submitted_revision = payload.get("revision")
    if type(submitted_revision) is not int or submitted_revision < 0:
        abort(400, description="The checklist revision is invalid.")
    if payload.get("content_hash") != case["content_hash"]:
        abort(409, description="The case or checklist changed. Reload it before saving.")

    element_reviews = validate_element_reviews(payload.get("element_reviews"), case, checklist)
    session.execute(insert(UscisChecklistReview).values(
        case_number=case_number, reviewer_id=reviewer_id, content_hash=case["content_hash"],
    ).on_conflict_do_nothing(index_elements=["case_number", "reviewer_id"]))
    review = session.get(UscisChecklistReview, (case_number, reviewer_id), with_for_update=True)
    require_current_content(review, case)
    if review.revision != submitted_revision:
        abort(409, description="This checklist was saved in another tab. Copy any unsaved edits before reloading.")
    if review.element_reviews != element_reviews:
        review.element_reviews = element_reviews
        review.revision += 1
    session.commit()
    return review_data(review)
