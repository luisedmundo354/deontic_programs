"""Authenticated, CSRF-protected review interfaces."""
from pathlib import Path
from typing import cast

from flask import Blueprint, abort, current_app, jsonify, request
from flask_login import current_user, login_required
from flask_wtf.csrf import generate_csrf
from .db import get_session
from .review_validation import SpanSide
from .reviews import assignment_for, review_data, save_review

api = Blueprint("api", __name__, url_prefix="/api")

@api.get("/session")
@login_required
def session_info():
    return jsonify(username=current_user.username, csrf_token=generate_csrf())

@api.get("/assignments/<assignment_id>")
@login_required
def assignment(assignment_id):
    row = assignment_for(get_session(), assignment_id, current_user.id)
    return jsonify(review_data(row))

@api.put("/assignments/<assignment_id>/draft")
@login_required
def draft(assignment_id):
    row = assignment_for(get_session(), assignment_id, current_user.id, lock=True)
    return jsonify(save_review(get_session(), row, request.get_json(silent=True)))

@api.post("/assignments/<assignment_id>/submit")
@login_required
def submit(assignment_id):
    row = assignment_for(get_session(), assignment_id, current_user.id, lock=True)
    return jsonify(save_review(get_session(), row, request.get_json(silent=True), submit=True))


@api.post("/assignments/<assignment_id>/evidence-scores")
@login_required
def evidence_scores(assignment_id: str):
    model_directory = current_app.config["EVIDENCE_MODEL_DIRECTORY"]
    if not model_directory:
        abort(404, description="Evidence scoring is not available.")
    session = get_session()
    item = assignment_for(session, assignment_id, current_user.id).item
    if not item.is_aao_inference_review:
        abort(404, description="Evidence scoring is not available for this review.")

    selection = request.get_json(silent=True)
    if not isinstance(selection, dict):
        abort(400, description="Select a passage to score.")
    if selection.get("content_hash") != item.content_hash:
        abort(409, description="This item's text changed. Reload the review.")
    side = selection.get("side")
    if side not in ("source", "representation"):
        abort(400, description="Select a passage within one text pane.")
    texts = {"source": item.source_text, "representation": item.representation_text}
    start, end, cursor = selection.get("start"), selection.get("end"), selection.get("cursor", 0)
    if (type(start) is not int or type(end) is not int or type(cursor) is not int
            or not 0 <= start < end <= len(texts[side]) or cursor < 0):
        abort(400, description="The evidence selection or results position is invalid.")
    selected_text = texts[side][start:end]
    if not selected_text.strip():
        abort(400, description="Select a passage to score.")
    session.close()

    from .evidence_blocks import opposite_side
    from .evidence_scoring import EvidenceBusyError, score_selection

    selected_side = cast(SpanSide, side)
    try:
        page = score_selection(
            Path(model_directory), selected_side, selected_text, texts[opposite_side(selected_side)], cursor,
        )
    except EvidenceBusyError as error:
        abort(429, description=str(error))
    except ValueError as error:
        abort(422, description=str(error))
    except TimeoutError as error:
        abort(503, description=str(error))
    except Exception:
        current_app.logger.exception("Evidence scoring failed for assignment %s", assignment_id)
        abort(503, description="The evidence scorer is temporarily unavailable.")
    return jsonify(page)
