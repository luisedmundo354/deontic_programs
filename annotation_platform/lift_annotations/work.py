"""Private document queue and annotation workspace."""
from flask import Blueprint, current_app, render_template, url_for
from flask_login import current_user, login_required
from .db import get_session
from .review_validation import issue_labels_for
from .review_presentation import review_presentation
from .reviews import active_assignments, assignment_for, review_data

work = Blueprint("work", __name__)

def ordered_assignments():
    rows = active_assignments(get_session(), current_user.id)
    return sorted(rows, key=lambda row: (
        row.item.document.position, row.item.document.title, row.item.document_id,
        row.item.position, row.item.id, row.id))

@work.get("/documents")
@login_required
def documents():
    rows = ordered_assignments()
    groups = {}
    for row in rows:
        key = row.item.document_id
        if key not in groups:
            groups[key] = {"document": row.item.document, "rows": []}
        groups[key]["rows"].append(row)
    cards = []
    for group in groups.values():
        entries = group["rows"]
        done = sum(row.status == "submitted" for row in entries)
        resume = next((row for row in entries if row.status != "submitted"), entries[0])
        cards.append(dict(document=group["document"], total=len(entries), done=done,
                          resume=resume, percent=round(done / len(entries) * 100)))
    return render_template("documents.html", cards=cards, total=len(rows),
                           done=sum(row.status == "submitted" for row in rows))

@work.get("/review/<assignment_id>")
@login_required
def review(assignment_id: str) -> str:
    row = assignment_for(get_session(), assignment_id, current_user.id)
    document = row.item.document
    context = row.item.review_context if document.presentation.note_only else None
    presentation = review_presentation(document.review_type, context)
    rows = ordered_assignments()
    if presentation.note_only:
        rows = [candidate for candidate in rows if candidate.item.document_id == row.item.document_id]
    index = next(position for position, candidate in enumerate(rows) if candidate.id == row.id)
    others = rows[index + 1:] + rows[:index]
    unfinished = next((candidate for candidate in others if candidate.status != "submitted"), None)
    boot = {
        "assignment_id": row.id, "source": row.item.source_text,
        "pane_titles": presentation.pane_titles, "note_only": presentation.note_only,
        "select_before_label": row.item.is_aao_inference_review,
        "completed_count": sum(candidate.status == "submitted" for candidate in rows), "total_count": len(rows),
        "representation": row.item.representation_text, "review": review_data(row),
        "save_url": url_for("api.draft", assignment_id=row.id),
        "submit_url": url_for("api.submit", assignment_id=row.id),
        "next_url": url_for("work.review", assignment_id=rows[index+1].id) if index+1 < len(rows) else url_for("work.documents"),
        "previous_url": url_for("work.review", assignment_id=rows[index-1].id) if index else None,
        "unfinished_url": url_for("work.review", assignment_id=unfinished.id) if unfinished else None,
    }
    if row.item.is_aao_inference_review and current_app.config["EVIDENCE_MODEL_DIRECTORY"]:
        boot["evidence_url"] = url_for("api.evidence_scores", assignment_id=row.id)
    return render_template("review.html", assignment=row, item=row.item, boot=boot, issue_labels=issue_labels_for(row.item),
                           presentation=presentation, case_context=context,
                           position=index+1, total=len(rows),
                           done=sum(candidate.status == "submitted" for candidate in rows))
