"""Focused admin mutations; callers commit or roll back the complete action."""
import re
from collections import Counter
from sqlalchemy import func, or_, select
from werkzeug.security import generate_password_hash
from .models import INCLUSION_DECISIONS, Assignment, AuditEvent, ReviewItem, User
from .reviews import lock_review_item

class AdminError(ValueError):
    pass

def audit(session, actor, action, entity, identifier, *, before=None, after=None, assignment_id=None):
    session.add(AuditEvent(
        actor_id=actor.id if actor else None,
        assignment_id=assignment_id,
        action=action,
        payload={"entity": entity, "id": identifier, "before": before, "after": after},
    ))

def account_data(user):
    return {"username": user.username, "role": user.role, "active": user.active}

def create_account(session, username, password, role="annotator", actor=None):
    username = username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username):
        raise AdminError("Use 3–64 letters, numbers, underscores, dots, or hyphens.")
    if role not in {"admin", "annotator"}:
        raise AdminError("Choose admin or annotator.")
    if len(password) < 12:
        raise AdminError("Use a password of at least 12 characters.")
    if session.scalar(select(User.id).where(User.username == username)):
        raise AdminError("That username already exists.")
    user = User(username=username, role=role, active=True,
                password_hash=generate_password_hash(password))
    session.add(user)
    session.flush()
    audit(session, actor, "user_created", "user", user.id, after=account_data(user))
    return user

def update_account(session, actor, user_id, role, active):
    if role not in {"admin", "annotator"}:
        raise AdminError("Choose admin or annotator.")
    # Match batch assignment's global account order, including the target.
    # Locking admins first could deadlock when the target sorts before an admin.
    locked_users = list(session.scalars(
        select(User).where(or_(User.role == "admin", User.id == user_id)).order_by(User.id)
        .with_for_update().execution_options(populate_existing=True)
    ))
    session.refresh(actor)
    if not actor.active or actor.role != "admin":
        raise AdminError("Your administrator access changed. Sign in again.")
    target = next((user for user in locked_users if user.id == user_id), None)
    if not target:
        raise AdminError("That account no longer exists.")
    if target.id == actor.id and (not active or role != "admin"):
        raise AdminError("You cannot deactivate or demote your own admin account.")
    remaining = sum(user.active for user in locked_users if user.id != target.id)
    if target.role == "admin" and target.active and (not active or role != "admin") and not remaining:
        raise AdminError("Keep at least one active administrator.")
    before = account_data(target)
    target.role, target.active = role, active
    if before != account_data(target):
        audit(session, actor, "user_updated", "user", target.id,
              before=before, after=account_data(target))

def selected_items(session, item_ids, document_id):
    item_ids = sorted(set(item_ids))
    if bool(item_ids) == bool(document_id):
        raise AdminError("Choose a document or individual items, not both.")
    query = select(ReviewItem)
    if document_id:
        query = query.where(ReviewItem.document_id == document_id,
                            ReviewItem.disposition == "included")
    else:
        query = query.where(ReviewItem.id.in_(item_ids))
    items = list(session.scalars(query.order_by(ReviewItem.id).with_for_update()
                                 .execution_options(populate_existing=True)))
    if not items or (item_ids and len(items) != len(item_ids)):
        raise AdminError("Choose existing included items.")
    if any(item.disposition != "included" for item in items):
        raise AdminError("Excluded items must be included before assignment.")
    return sorted(items, key=lambda item: (item.document_id, item.position, item.id))

def assign_items(session, actor, item_ids, document_id, user_ids, target_count):
    try:
        target_count = int(target_count)
    except (TypeError, ValueError):
        raise AdminError("Reviews per item must be a positive whole number.")
    if target_count < 1:
        raise AdminError("Reviews per item must be at least one.")
    items = selected_items(session, item_ids, document_id)
    user_ids = sorted(set(user_ids))
    pool = list(session.scalars(
        select(User).where(User.id.in_(user_ids), User.active.is_(True))
        .order_by(User.id).with_for_update(read=True)
        .execution_options(populate_existing=True)
    ))
    if not pool or len(pool) != len(user_ids):
        raise AdminError("Choose one or more active reviewers.")
    rows = list(session.scalars(
        select(Assignment).where(Assignment.item_id.in_([item.id for item in items]))
    ))
    all_users = {user.id: user for user in session.scalars(select(User))}
    workload = Counter(dict(session.execute(
        select(Assignment.user_id, func.count()).join(ReviewItem)
        .where(Assignment.user_id.in_(user_ids),
               Assignment.status.in_(["assigned", "in_progress", "deferred"]),
               ReviewItem.disposition == "included")
        .group_by(Assignment.user_id)
    ).all()))
    count = 0
    for item in items:
        existing = {row.user_id: row for row in rows if row.item_id == item.id}
        covered = {
            user_id for user_id, row in existing.items()
            if row.status != "withdrawn"
            and (all_users[user_id].active or row.status == "submitted")
        }
        needed = max(0, target_count - len(covered))
        candidates = sorted(
            (user for user in pool if user.id not in covered),
            key=lambda user: (workload[user.id], user.username, user.id),
        )
        if len(candidates) < needed:
            raise AdminError(
                f'"{item.title}" needs {needed} more distinct reviewers. '
                "Choose a larger pool or a smaller target."
            )
        for user in candidates[:needed]:
            row = existing.get(user.id)
            before = {"status": row.status} if row else None
            if row:
                row.status = ("submitted" if row.review and row.review.submitted_at else
                              "in_progress" if row.review else "assigned")
            else:
                row = Assignment(item_id=item.id, user_id=user.id, status="assigned")
                session.add(row)
                session.flush()
            audit(session, actor, "assignment_restored" if before else "assignment_created",
                  "assignment", row.id, before=before,
                  after={"status": row.status, "user_id": user.id, "item_id": item.id},
                  assignment_id=row.id)
            workload[user.id] += row.status != "submitted"
            count += 1
    return count

def set_disposition(session, actor, item_id, disposition, reason):
    if disposition not in INCLUSION_DECISIONS:
        raise AdminError("Choose included or excluded.")
    reason = reason.strip()
    if len(reason) > 2000 or (disposition != "included" and not reason):
        raise AdminError("Give a reason of up to 2,000 characters for excluding an item.")
    item = session.scalar(
        select(ReviewItem).where(ReviewItem.id == item_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if not item:
        raise AdminError("That item no longer exists.")
    before = {"disposition": item.disposition, "reason": item.disposition_reason}
    item.disposition, item.disposition_reason = disposition, reason
    after = {"disposition": disposition, "reason": reason}
    if before != after:
        audit(session, actor, "item_disposition", "item", item.id, before=before, after=after)

def change_assignment(session, actor, assignment_id, action):
    if not lock_review_item(session, assignment_id):
        raise AdminError("That assignment no longer exists.")
    row = session.scalar(
        select(Assignment).where(Assignment.id == assignment_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    session.expire(row, ["review"])
    if row.review:
        session.refresh(row.review)
    before = row.status
    if action == "withdraw":
        row.status = "withdrawn"
    elif action == "defer" and row.status in {"assigned", "in_progress", "deferred"}:
        row.status = "deferred"
    elif action == "resume" and row.status in {"withdrawn", "deferred"}:
        row.status = ("submitted" if row.review and row.review.submitted_at else
                      "in_progress" if row.review else "assigned")
    else:
        raise AdminError("That transition is not available for this assignment.")
    if row.status != before:
        audit(session, actor, "assignment_updated", "assignment", row.id,
              before={"status": before}, after={"status": row.status}, assignment_id=row.id)
