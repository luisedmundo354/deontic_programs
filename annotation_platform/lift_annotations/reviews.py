"""Lock and atomically persist private annotation judgments."""
from flask import abort
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Assignment, AuditEvent, Review, ReviewItem, SpanIssue, now
from .review_validation import validate_payload

def assignment_for(session, assignment_id, user_id, lock=False):
    if lock and not lock_review_item(session, assignment_id, user_id):
        abort(404, description="This assignment is not available.")
    query = select(Assignment).where(Assignment.id == assignment_id, Assignment.user_id == user_id)
    if lock:
        query = query.with_for_update()
    assignment = session.scalar(query)
    if not assignment or assignment.status == "withdrawn" or assignment.item.disposition != "included":
        abort(404, description="This assignment is not available.")
    return assignment

def lock_review_item(session, assignment_id, user_id=None):
    query = select(ReviewItem).join(Assignment, Assignment.item_id == ReviewItem.id)
    query = query.where(Assignment.id == assignment_id)
    if user_id is not None:
        query = query.where(Assignment.user_id == user_id)
    return session.scalar(query.with_for_update(read=True, of=ReviewItem)
                          .execution_options(populate_existing=True))

def active_assignments(session, user_id):
    return list(session.scalars(select(Assignment).join(ReviewItem).where(
        Assignment.user_id == user_id, Assignment.status != "withdrawn",
        ReviewItem.disposition == "included"
    )).all())

def issue_data(issue):
    return {key: getattr(issue, key) for key in
            ("id", "side", "start", "end", "quote", "label", "comment", "link_group")}

def review_data(assignment):
    review = assignment.review
    return {
        "revision": review.revision if review else 0,
        "content_hash": assignment.item.content_hash,
        "rating": review.rating if review else None,
        "cannot_assess": review.cannot_assess if review else False,
        "comment": review.comment if review else "",
        "issues": [issue_data(issue) for issue in review.issues] if review else [],
        "submitted": assignment.status == "submitted",
        "submitted_at": review.submitted_at.isoformat() if review and review.submitted_at else None,
    }

def save_review(session: Session, assignment: Assignment, payload: object, submit: bool = False) -> dict[str, object]:
    judgment = validate_payload(payload, assignment.item, submit=submit)
    issues = judgment["issues"]
    review = assignment.review
    token = judgment["submission_token"]
    if assignment.status == "submitted":
        if submit and review and review.submission_token == token:
            return review_data(assignment)
        abort(409, description="This review is submitted and read-only.")
    if judgment["revision"] != (review.revision if review else 0):
        abort(409, description="Another tab saved a newer version. Keep a copy of your work before reloading.")
    identifiers = [issue["id"] for issue in issues]
    if identifiers and session.scalar(select(SpanIssue.id).where(
            SpanIssue.id.in_(identifiers), SpanIssue.review_id != assignment.id).limit(1)):
        abort(400, description="An issue belongs to another review.")
    if not review:
        review = Review(assignment_id=assignment.id, revision=0)
        assignment.review = review
        session.add(review)
    # Preserve stable IDs and delete only issues removed from this review.
    existing = {issue.id: issue for issue in review.issues}
    wanted = set(identifiers)
    for issue in list(review.issues):
        if issue.id not in wanted:
            review.issues.remove(issue)
    for values in issues:
        issue = existing.get(values["id"])
        if issue is None:
            issue = SpanIssue(**values)
            review.issues.append(issue)
        else:
            for key, value in values.items():
                setattr(issue, key, value)
    review.rating = judgment["rating"]
    review.cannot_assess = judgment["cannot_assess"]
    review.comment = judgment["comment"]
    review.revision += 1
    review.updated_at = now()
    assignment.status = "submitted" if submit else "in_progress"
    if submit:
        review.submitted_at, review.submission_token = now(), token
    try:
        session.flush()
        result = review_data(assignment)
        if submit:
            session.add(AuditEvent(actor_id=assignment.user_id, assignment_id=assignment.id,
                                   action="submitted", payload=result))
        session.commit()
    except IntegrityError:
        session.rollback()
        abort(409, description="A save identifier is already in use. Keep your work and retry with a new submission.")
    return result

def reopen_review(session, assignment, actor):
    if not actor.active or actor.role != "admin":
        abort(403, description="Only an admin can reopen a submitted review.")
    item = lock_review_item(session, assignment.id)
    if not item or item.disposition != "included":
        abort(409, description="Include the item before reopening its review.")
    assignment = session.scalar(select(Assignment).where(Assignment.id == assignment.id)
                                .with_for_update().execution_options(populate_existing=True))
    session.expire(assignment, ["review"])
    if assignment.status != "submitted":
        abort(409, description="This review has not been submitted.")
    session.refresh(assignment.review)
    session.add(AuditEvent(actor_id=actor.id, assignment_id=assignment.id,
                           action="reopened", payload=review_data(assignment)))
    assignment.status = "in_progress"
    assignment.review.submitted_at = None
    assignment.review.submission_token = None
    assignment.review.revision += 1
    session.commit()
