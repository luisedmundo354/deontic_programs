"""Verify inspection, preserved submission versions, and portable exports."""
import csv
import io
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from lift_annotations import exports
from lift_annotations.models import Assignment, AuditEvent, Review, ReviewItem


def submit(client, login, assignment_id, payload):
    token = login()
    payload.update(rating=4, comment="Saved assessment.", submission_token=str(uuid.uuid4()))
    payload["issues"] = [{
        "id": str(uuid.uuid4()), "side": "source", "start": 0, "end": 6,
        "quote": "Before", "label": "missing", "comment": "This requirement is missing.",
        "link_group": None,
    }]
    response = client.post(
        f"/api/assignments/{assignment_id}/submit", json=payload,
        headers={"X-CSRFToken": token},
    )
    assert response.status_code == 200
    return response.json


def test_admin_inspects_other_judgments_and_reopening_preserves_versions(app, client, login, payload, assignment_id):
    original = submit(client, login, assignment_id, payload)
    token = login("admin")
    page = client.get(f"/admin/reviews/{assignment_id}")
    assert page.status_code == 200
    assert "Saved assessment." in page.text and "This requirement is missing." in page.text
    assert "admin-review-data" in page.text and 'id="review-data"' not in page.text
    assert "Reopen submitted review" in page.text
    assert client.get(f"/api/assignments/{assignment_id}").status_code == 404
    assert client.post(f"/admin/reviews/{assignment_id}/reopen", data={
        "csrf_token": token
    }).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        review = session.get(Review, assignment_id)
        assert review.revision == 2 and review.rating == 4 and review.submitted_at is None
        events = list(session.scalars(select(AuditEvent).order_by(AuditEvent.created_at)))
        assert [event.action for event in events] == ["submitted", "reopened"]
        assert all(event.payload == original for event in events)
    data = client.get("/admin/exports/json").json
    assert len(data["audit_events"]) == 2
    assert data["reviews"][0]["revision"] == 2


def test_excluding_item_hides_work_and_blocks_saves_without_deleting_review(app, client, login, payload, assignment_id):
    submit(client, login, assignment_id, payload)
    token = login("admin")
    item_id = app.config["FIXTURE_IDS"]["item"]
    assert client.post(f"/admin/items/{item_id}/disposition", data={
        "csrf_token": token, "disposition": "excluded", "reason": "Outside the study"
    }).status_code == 302
    assert client.get(f"/admin/reviews/{assignment_id}").status_code == 200
    assert client.post(f"/admin/reviews/{assignment_id}/reopen", data={
        "csrf_token": token
    }).status_code == 409
    data = client.get("/admin/exports/json").json
    assert data["items"][0]["disposition_reason"] == "Outside the study"
    assert data["reviews"][0]["rating"] == 4
    assert len(data["audit_events"]) == 2
    token = login()
    assert client.get(f"/review/{assignment_id}").status_code == 404
    assert "Test document" not in client.get("/documents").text
    assert client.put(f"/api/assignments/{assignment_id}/draft", json=payload,
                      headers={"X-CSRFToken": token}).status_code == 404
    with Session(app.extensions["annotation_engine"]) as session:
        assert session.get(Review, assignment_id).submitted_at is not None
        assert len(list(session.scalars(select(Assignment)))) == 2
    token = login("admin")
    assert client.post(f"/admin/items/{item_id}/disposition", data={
        "csrf_token": token, "disposition": "included", "reason": "Back in scope"
    }).status_code == 302
    login()
    assert client.get(f"/review/{assignment_id}").status_code == 200


def test_json_and_csv_exports_match_known_review_without_credentials(app, client, login, payload, assignment_id):
    submit(client, login, assignment_id, payload)
    token = login("admin")
    # Retain a withdrawn submission and escape spreadsheet formulas.
    assert client.post(f"/admin/assignments/{assignment_id}/status", data={
        "csrf_token": token, "action": "withdraw"
    }).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        session.get(ReviewItem, app.config["FIXTURE_IDS"]["item"]).title = "=HYPERLINK(test)"
        hashes = [user.password_hash for user in session.scalars(select(exports.User))]
        session.commit()
    response = client.get("/admin/exports/json")
    assert response.status_code == 200 and response.mimetype == "application/json"
    assert "attachment;" in response.headers["Content-Disposition"]
    assert response.headers["Cache-Control"] == "no-store"
    assert not any(value in response.text for value in hashes)
    assert "password" not in response.text and "submission_token" not in response.text
    data = response.json
    assert data["schema_version"] == 1
    assert len(data["users"]) == 3 and len(data["assignments"]) == 2
    assert data["reviews"][0]["issues"][0]["start"] == 0
    assert data["reviews"][0]["issues"][0]["quote"] == "Before"
    assert data["items"][0]["code"] == "inspect(Aircraft)."
    response = client.get("/admin/exports/csv")
    assert response.status_code == 200 and response.mimetype == "text/csv"
    rows = list(csv.DictReader(io.StringIO(response.text)))
    row = next(row for row in rows if row["assignment_id"] == assignment_id)
    assert row["item_title"] == "'=HYPERLINK(test)"
    assert row["annotator_username"] == "reviewer" and row["assignment_status"] == "withdrawn"
    assert row["has_submission"] == "True" and row["rating"] == "4"
    assert row["issue_count"] == row["source_issue_count"] == "1"
    assert row["representation_issue_count"] == "0"
    assert row["item_disposition"] == "included"
    pending = next(row for row in rows if row["assignment_id"] != assignment_id)
    assert pending["rating"] == "" and pending["has_submission"] == "False"


def test_snapshot_is_repeatable_and_read_only(app, monkeypatch):
    engine = app.extensions["annotation_engine"]
    item_id = app.config["FIXTURE_IDS"]["item"]
    real_snapshot = exports.snapshot_data

    def concurrent_change(session):
        assert session.scalar(text("SHOW transaction_isolation")) == "repeatable read"
        assert session.scalar(text("SHOW transaction_read_only")) == "on"
        session.scalar(select(ReviewItem.id))  # Establish the snapshot.
        with Session(engine) as writer:
            item = writer.get(ReviewItem, item_id)
            item.disposition, item.disposition_reason = "excluded", "Changed during export"
            writer.commit()
        return real_snapshot(session)

    monkeypatch.setattr(exports, "snapshot_data", concurrent_change)
    data = exports.project_snapshot(engine)
    assert data["items"][0]["disposition"] == "included"
    with Session(engine) as session:
        assert session.get(ReviewItem, item_id).disposition == "excluded"


def test_contradiction_pair_is_visible_in_inspection_and_export(app, client, login, payload, assignment_id):
    token = login()
    texts = app.config["FIXTURE_IDS"]
    group = str(uuid.uuid4())
    spans = []
    for side, quote, note in (
        ("source", "flight", "Original claim"), ("representation", "inspect", "Conflicting claim")
    ):
        start = texts[side].index(quote)
        spans.append({
            "id": str(uuid.uuid4()), "side": side, "start": start, "end": start + len(quote),
            "quote": quote, "label": "contradictory", "comment": note, "link_group": group,
        })
    payload.update(issues=spans, rating=2, submission_token=str(uuid.uuid4()))
    response = client.post(f"/api/assignments/{assignment_id}/submit", json=payload,
                           headers={"X-CSRFToken": token})
    assert response.status_code == 200, response.json
    login("admin")
    page = client.get(f"/admin/reviews/{assignment_id}")
    assert page.status_code == 200
    assert "Counterpart in Original rule" in page.text and "Counterpart in Representation" in page.text
    for span in spans:
        assert span["comment"] in page.text and f'data-inspection-jump="{span["id"]}"' in page.text
    exported = client.get("/admin/exports/json").json
    assert exported["reviews"][0]["issues"] == spans
    assert exported["audit_events"][0]["payload"]["issues"] == spans


def test_spreadsheet_prefixes_are_escaped():
    for value in ("=1+1", "+123", "-1+2", "@SUM(A1)", "  =test", "\ttext", "\ntext"):
        assert exports.csv_cell(value) == "'" + value
    for value in ("Normal text", "Rule - one", "", None, 3, True):
        assert exports.csv_cell(value) == value
