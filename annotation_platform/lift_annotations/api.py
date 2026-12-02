"""Authenticated, CSRF-protected review interfaces."""
from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required
from flask_wtf.csrf import generate_csrf
from .db import get_session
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
