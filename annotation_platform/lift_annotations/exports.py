"""Credential-free exports taken from one repeatable, read-only snapshot."""
import csv
import io
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from .models import Assignment, AuditEvent, Document, Review, ReviewItem, User
from .reviews import review_data

def project_snapshot(engine):
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            with Session(bind=connection) as session:
                return snapshot_data(session)

def snapshot_data(session):
    users = list(session.scalars(select(User).order_by(User.username)))
    documents = list(session.scalars(select(Document).order_by(Document.position, Document.id)))
    items = list(session.scalars(select(ReviewItem).order_by(ReviewItem.document_id, ReviewItem.position, ReviewItem.id)))
    assignments = list(session.scalars(
        select(Assignment).options(selectinload(Assignment.item),
                                   selectinload(Assignment.review).selectinload(Review.issues))
        .order_by(Assignment.id)
    ))
    events = list(session.scalars(select(AuditEvent).order_by(AuditEvent.created_at, AuditEvent.id)))
    return {
        "schema_version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "users": [{"id": user.id, "username": user.username, "role": user.role,
                   "active": user.active} for user in users],
        "documents": [{"id": document.id, "title": document.title,
                       "source_label": document.source_label, "position": document.position}
                      for document in documents],
        "items": [{
            key: getattr(item, key) for key in (
                "id", "document_id", "title", "position", "source_text", "representation_text",
                "code", "language", "content_hash", "disposition", "disposition_reason"
            )
        } for item in items],
        "assignments": [{
            "id": row.id, "item_id": row.item_id, "user_id": row.user_id,
            "status": row.status, "created_at": row.created_at.isoformat(),
        } for row in assignments],
        "reviews": [{"assignment_id": row.id,
                     "updated_at": row.review.updated_at.isoformat(), **review_data(row)}
                    for row in assignments if row.review],
        "audit_events": [{
            "id": event.id, "actor_id": event.actor_id, "assignment_id": event.assignment_id,
            "action": event.action, "payload": event.payload,
            "created_at": event.created_at.isoformat(),
        } for event in events],
    }

def csv_cell(value):
    if isinstance(value, str) and (
            value.lstrip().startswith(("=", "+", "-", "@"))
            or value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value

def summary_csv(data):
    documents = {row["id"]: row for row in data["documents"]}
    items = {row["id"]: row for row in data["items"]}
    users = {row["id"]: row for row in data["users"]}
    reviews = {row["assignment_id"]: row for row in data["reviews"]}
    fields = [
        "document_id", "document_title", "item_id", "item_title", "language",
        "annotator_id", "annotator_username", "account_active", "assignment_id",
        "assignment_status", "has_submission", "rating", "cannot_assess",
        "review_revision", "issue_count", "source_issue_count",
        "representation_issue_count", "submitted_at", "item_disposition", "disposition_reason",
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for assignment in data["assignments"]:
        item = items[assignment["item_id"]]
        document = documents[item["document_id"]]
        user = users[assignment["user_id"]]
        review = reviews.get(assignment["id"], {})
        issues = review.get("issues", [])
        row = {
            "document_id": document["id"], "document_title": document["title"],
            "item_id": item["id"], "item_title": item["title"], "language": item["language"],
            "annotator_id": user["id"], "annotator_username": user["username"],
            "account_active": user["active"], "assignment_id": assignment["id"],
            "assignment_status": assignment["status"],
            "has_submission": bool(review.get("submitted_at")),
            "rating": review.get("rating"), "cannot_assess": review.get("cannot_assess", False),
            "review_revision": review.get("revision", 0), "issue_count": len(issues),
            "source_issue_count": sum(issue["side"] == "source" for issue in issues),
            "representation_issue_count": sum(issue["side"] == "representation" for issue in issues),
            "submitted_at": review.get("submitted_at"), "item_disposition": item["disposition"],
            "disposition_reason": item["disposition_reason"],
        }
        writer.writerow({key: csv_cell(value) for key, value in row.items()})
    return output.getvalue()
