"""Administrator pages and POST actions for the prepared annotation project."""
from collections import Counter
from datetime import datetime, timezone
from itertools import groupby

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from .admin_actions import AdminError, assign_items, change_assignment, create_account, set_disposition, update_account
from .case_validation import validate_case_content
from .db import get_session
from .review_presentation import review_presentation
from .exports import project_snapshot, summary_csv
from .models import INCLUSION_DECISIONS, Assignment, AuditEvent, Document, FactualCase, Review, ReviewItem, User
from .rule_labels import item_indices
from .reviews import reopen_review, review_data
from .verified_case_views import get_case_reference

admin = Blueprint("admin", __name__, url_prefix="/admin")
STATUSES = ("assigned", "in_progress", "submitted", "deferred", "withdrawn")


@admin.before_request
@login_required
def require_admin():
    if current_user.role != "admin":
        abort(403, description="Administrator access is required.")


@admin.errorhandler(AdminError)
def invalid_action(error):
    get_session().rollback()
    return render_template("admin/error.html", message=str(error)), 400


@admin.errorhandler(IntegrityError)
def conflicting_action(error):
    get_session().rollback()
    return render_template(
        "admin/error.html",
        message="Another action changed this record. Refresh and try again; usernames and assignments must be unique.",
    ), 409


def finish(message, endpoint, **values):
    get_session().commit()
    flash(message)
    return redirect(url_for(endpoint, **values))


@admin.get("/cases")
def cases() -> str:
    case_records = get_session().scalars(select(FactualCase).order_by(FactualCase.id)).all()
    return render_template("admin/cases.html", case_records=case_records)


def _get_factual_case(case_id: str, *, lock: bool = False) -> FactualCase:
    case_record = get_session().get(FactualCase, case_id, with_for_update=lock)
    if case_record is None:
        abort(404)
    return case_record


@admin.get("/cases/<case_id>")
def case_detail(case_id: str) -> str:
    case_record = _get_factual_case(case_id)
    return _render_case(case_record, case_record.content())


def _render_case(case_record: FactualCase, fields: dict, **context) -> str:
    return render_template("admin/case.html", case_record=case_record, fields=fields,
                           verified=get_case_reference(get_session(), case_record, fields), **context)


@admin.get("/cases/<case_id>/code")
def case_code(case_id: str) -> str:
    case_record = _get_factual_case(case_id)
    verified = get_case_reference(get_session(), case_record, case_record.content(), include_program=True)
    if verified is None:
        abort(404)
    return render_template("admin/case_code.html", case_record=case_record, verified=verified)


@admin.post("/cases/<case_id>/save", endpoint="save_case", defaults={"change_readiness": False})
@admin.post("/cases/<case_id>/readiness", endpoint="case_readiness", defaults={"change_readiness": True})
def update_case(case_id: str, change_readiness: bool):
    case_record = _get_factual_case(case_id, lock=True)
    fields = {name: request.form.get(name, "") for name in ("facts", "query", "label")}
    try:
        content = validate_case_content(fields)
        if change_readiness:
            readiness = request.form.get("readiness")
            if readiness not in ("draft", "ready"):
                raise ValueError("Choose a readiness action.")
            if content != case_record.content():
                raise ValueError("Save your edits before changing readiness.")
            case_record.ready = readiness == "ready"
        elif content != case_record.content():
            case_record.facts = content["facts"]
            case_record.query = content["query"]
            case_record.label = content["label"]
            case_record.ready = False
    except ValueError as error:
        return _render_case(case_record, fields, error=str(error)), 400
    message = "Case saved."
    if change_readiness:
        message = "Case marked Ready." if case_record.ready else "Case returned to Draft."
    return finish(message, "admin.case_detail", case_id=case_id)


def ordered_documents():
    return list(get_session().scalars(
        select(Document).order_by(Document.position, Document.title, Document.id)
    ))


def ordered_users():
    return list(get_session().scalars(select(User).order_by(User.username)))


def assignment_query():
    return select(Assignment).options(
        selectinload(Assignment.item).selectinload(ReviewItem.document),
        selectinload(Assignment.review).selectinload(Review.issues),
    )


@admin.get("")
@admin.get("/")
def overview():
    session = get_session()
    users = ordered_users()
    items = list(session.scalars(select(ReviewItem)))
    rows = list(session.scalars(assignment_query()))
    active = [row for row in rows
              if row.item.disposition == "included" and row.status != "withdrawn"]
    counts = Counter(row.status for row in active)
    documents = []
    for document in ordered_documents():
        document_items = [item for item in items if item.document_id == document.id]
        document_rows = [row for row in active if row.item.document_id == document.id]
        documents.append({
            "document": document,
            "included": sum(item.disposition == "included" for item in document_items),
            "total": len(document_items),
            "counts": Counter(row.status for row in document_rows),
            "assignments": len(document_rows),
        })
    events = list(session.scalars(
        select(AuditEvent).order_by(AuditEvent.created_at.desc(), AuditEvent.id).limit(20)
    ))
    return render_template(
        "admin/overview.html", users=users, people={user.id: user for user in users},
        documents=documents, counts=counts, total=len(active), events=events,
        dispositions=Counter(item.disposition for item in items), statuses=STATUSES[:-1],
    )


@admin.get("/users")
def users():
    return render_template("admin/users.html", users=ordered_users())


@admin.post("/users")
def add_user():
    password = request.form.get("password", "")
    if password != request.form.get("password_confirm", ""):
        raise AdminError("The two passwords do not match.")
    user = create_account(
        get_session(), request.form.get("username", ""), password,
        request.form.get("role", ""), current_user,
    )
    return finish(f"Account created for {user.username}.", "admin.users")


@admin.post("/users/<user_id>")
def edit_user(user_id):
    if request.form.get("active") not in {"yes", "no"}:
        raise AdminError("Choose an active or inactive account.")
    update_account(
        get_session(), current_user, user_id, request.form.get("role", ""),
        request.form["active"] == "yes",
    )
    return finish("Account updated. Existing reviews are retained.", "admin.users")


@admin.get("/assignments")
def assignments():
    session = get_session()
    query = assignment_query().join(ReviewItem)
    document_id = request.args.get("document", "")
    user_id = request.args.get("user", "")
    status = request.args.get("status", "")
    if document_id:
        query = query.where(ReviewItem.document_id == document_id)
    if user_id:
        query = query.where(Assignment.user_id == user_id)
    if status:
        if status not in STATUSES:
            abort(400, description="Choose a valid assignment status.")
        query = query.where(Assignment.status == status)
    rows = list(session.scalars(query.order_by(
        ReviewItem.document_id, ReviewItem.position, Assignment.created_at, Assignment.id
    )))
    people = ordered_users()
    items = list(session.scalars(
        select(ReviewItem).options(selectinload(ReviewItem.document))
        .where(ReviewItem.disposition == "included")
        .order_by(ReviewItem.document_id, ReviewItem.position, ReviewItem.id)
    ))
    return render_template(
        "admin/assignments.html", rows=rows, documents=ordered_documents(),
        users=people, people={user.id: user for user in people}, items=items, statuses=STATUSES,
        filters={"document": document_id, "user": user_id, "status": status},
        indices=item_indices(session, items + [row.item for row in rows]),
    )


@admin.post("/assignments")
def add_assignments():
    count = assign_items(
        get_session(), current_user, request.form.getlist("item_ids"),
        request.form.get("document_id", ""), request.form.getlist("user_ids"),
        request.form.get("target_count", "2"),
    )
    return finish(
        f"{count} assignment(s) created or restored. Existing coverage was kept.",
        "admin.assignments",
    )


@admin.post("/assignments/<assignment_id>/status")
def assignment_status(assignment_id):
    change_assignment(get_session(), current_user, assignment_id, request.form.get("action", ""))
    return finish("Assignment updated. Saved judgments are retained.", "admin.inspect", assignment_id=assignment_id)


@admin.get("/items")
def items():
    query = select(ReviewItem).join(Document).options(selectinload(ReviewItem.document))
    document_id = request.args.get("document", "")
    disposition = request.args.get("disposition", "")
    if document_id:
        query = query.where(ReviewItem.document_id == document_id)
    if disposition:
        if disposition not in INCLUSION_DECISIONS:
            abort(400, description="Choose a valid inclusion decision.")
        query = query.where(ReviewItem.disposition == disposition)
    rows = list(get_session().scalars(query.order_by(
        Document.position, Document.title, Document.id, ReviewItem.position, ReviewItem.id
    )))
    return render_template(
        "admin/items.html", items=rows, documents=ordered_documents(), dispositions=INCLUSION_DECISIONS,
        filters={"document": document_id, "disposition": disposition},
        indices=item_indices(get_session(), rows),
        item_groups=[list(group) for _, group in groupby(rows, key=lambda item: item.document_id)],
    )


@admin.post("/items/<item_id>/disposition")
def item_disposition(item_id):
    set_disposition(
        get_session(), current_user, item_id, request.form.get("disposition", ""),
        request.form.get("reason", ""),
    )
    return finish("Inclusion decision saved. All assignments and reviews are retained.", "admin.items",
                  document=request.args.get("document", ""), disposition=request.args.get("disposition", ""))


@admin.get("/reviews/<assignment_id>")
def inspect(assignment_id):
    session = get_session()
    row = session.scalar(assignment_query().where(Assignment.id == assignment_id))
    if not row:
        abort(404)
    document = row.item.document
    context = row.item.review_context if document.presentation.note_only else None
    presentation = review_presentation(document.review_type, context)
    events = list(session.scalars(
        select(AuditEvent).where(AuditEvent.assignment_id == assignment_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
    ))
    people = {user.id: user for user in ordered_users()}
    boot = {
        "source": row.item.source_text, "representation": row.item.representation_text,
        "issues": review_data(row)["issues"],
    }
    return render_template(
        "admin/review.html", assignment=row, item=row.item, review=review_data(row),
        annotator=people[row.user_id], events=events, people=people, boot=boot,
        presentation=presentation, case_context=context,
        item_number=item_indices(session, [row.item])[row.item.id],
    )


@admin.post("/reviews/<assignment_id>/reopen")
def reopen(assignment_id):
    row = get_session().get(Assignment, assignment_id)
    if not row:
        abort(404)
    reopen_review(get_session(), row, current_user)
    flash("Review reopened. The previous submission remains in the audit history.")
    return redirect(url_for("admin.inspect", assignment_id=assignment_id))


@admin.get("/exports")
def exports():
    return render_template("admin/exports.html")


@admin.get("/exports/<format>")
def download(format):
    if format not in {"json", "csv"}:
        abort(404)
    data = project_snapshot(current_app.extensions["annotation_engine"])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if format == "json":
        content = current_app.json.dumps(data, ensure_ascii=False, indent=2)
        mimetype = "application/json"
    else:
        content = summary_csv(data)
        mimetype = "text/csv"
    response = current_app.response_class(content, mimetype=mimetype)
    response.headers["Content-Disposition"] = f'attachment; filename="deonticbench-{stamp}.{format}"'
    return response
