import uuid
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest
from lift_annotations.models import Assignment, AuditEvent, Review, ReviewItem, User
from lift_annotations.review_batches import INFERENCE_REVIEW_DOCUMENT_ID
from lift_annotations.review_validation import validate_spans
from lift_annotations.reviews import reopen_review

def headers(token):
    return {"X-CSRFToken": token}

def endpoint(identifier, action="draft"):
    return f"/api/assignments/{identifier}/{action}"

@pytest.mark.parametrize(("document_id", "limit"), [(INFERENCE_REVIEW_DOCUMENT_ID, 300), ("other-document", 100)])
def test_highlight_limit_is_specific_to_the_aao_inference_batch(document_id, limit):
    item = ReviewItem(document_id=document_id, source_text="x" * (limit + 1))
    highlights = [
        {"id": str(uuid.uuid4()), "side": "source", "start": index, "end": index + 1,
         "quote": "x", "label": "missing"}
        for index in range(limit + 1)
    ]
    assert len(validate_spans(highlights[:limit], item, submit=False)) == limit
    with pytest.raises(BadRequest, match=f"at most {limit} highlights"):
        validate_spans(highlights, item, submit=False)

def test_health_and_anonymous_access(client, assignment_id):
    assert client.get("/health").json == {"status": "ok"}
    assert client.get(f"/api/assignments/{assignment_id}").status_code == 401

def test_login_rejects_bad_password(client, login):
    assert login(password="wrong") is None
    assert client.get("/api/session").status_code == 401

def test_private_assignments_and_csrf(app, client, login, assignment_id, payload):
    token = login()
    other = app.config["FIXTURE_IDS"]["assignments"]["other"]
    assert client.get(f"/api/assignments/{other}").status_code == 404
    assert client.put(endpoint(assignment_id), json=payload).status_code == 400
    assert client.put(endpoint(assignment_id), json=payload, headers=headers(token)).status_code == 200

def test_unicode_overlapping_spans_round_trip(app, client, login, assignment_id, payload):
    token = login()
    text = app.config["FIXTURE_IDS"]["source"]
    start = text.index("flight")
    payload["issues"] = [
        dict(id=str(uuid.uuid4()), side="source", start=start, end=start+6,
             quote="flight", label="missing", comment="Unicode offset", link_group=None),
        dict(id=str(uuid.uuid4()), side="source", start=start, end=len(text),
             quote=text[start:], label="incorrect", comment="", link_group=None),
    ]
    result = client.put(endpoint(assignment_id), json=payload, headers=headers(token))
    assert result.status_code == 200, result.json
    assert result.json["revision"] == 1
    loaded = client.get(f"/api/assignments/{assignment_id}").json
    assert {span["id"] for span in loaded["issues"]} == {span["id"] for span in payload["issues"]}
    assert loaded["issues"][0]["start"] == start

def span_payload(text, side, label="contradictory", *, quote="flight", group=None):
    start = text.index(quote)
    return dict(id=str(uuid.uuid4()), side=side, start=start, end=start + len(quote), quote=quote,
                label=label, comment="", link_group=group)

def test_draft_contradiction_can_be_unpaired_until_submission(app, client, login, assignment_id, payload):
    token = headers(login())
    original = span_payload(app.config["FIXTURE_IDS"]["source"], "source")
    payload["issues"] = [original]
    saved = client.put(endpoint(assignment_id), json=payload, headers=token)
    assert saved.status_code == 200 and saved.json["issues"] == [original]
    payload.update(revision=saved.json["revision"], rating=4, submission_token=str(uuid.uuid4()))

    blocked = client.post(endpoint(assignment_id, "submit"), json=payload, headers=token)
    assert blocked.status_code == 400 and "for every contradiction" in blocked.json["message"]
    loaded = client.get(f"/api/assignments/{assignment_id}").json
    assert loaded["revision"] == payload["revision"] and not loaded["submitted"]

    group = str(uuid.uuid4())
    original["link_group"] = group
    representation = span_payload(
        app.config["FIXTURE_IDS"]["representation"], "representation", quote="inspect", group=group,
    )
    payload["issues"].append(representation)
    submitted = client.post(endpoint(assignment_id, "submit"), json=payload, headers=token)
    assert submitted.status_code == 200, submitted.json
    assert submitted.json["submitted"]
    assert {issue["id"]: issue for issue in submitted.json["issues"]} == {
        original["id"]: original, representation["id"]: representation,
    }

@pytest.mark.parametrize("sides", [
    ("source",), ("representation",), ("source", "source"),
    ("source", "representation", "source"),
])
def test_invalid_contradiction_groups_are_rejected_even_in_drafts(app, client, login, assignment_id, payload, sides):
    token = headers(login())
    texts = app.config["FIXTURE_IDS"]
    group = str(uuid.uuid4())
    payload["issues"] = [span_payload(texts[side], side, group=group) for side in sides]
    rejected = client.put(endpoint(assignment_id), json=payload, headers=token)
    assert rejected.status_code == 400 and "one highlight from each text" in rejected.json["message"]
    assert client.get(f"/api/assignments/{assignment_id}").json["issues"] == []

@pytest.mark.parametrize(("side", "label"), [
    ("source", "missing"), ("source", "incorrect"), ("representation", "unsupported"),
])
def test_only_contradictions_can_have_links(app, client, login, assignment_id, payload, side, label):
    token = headers(login())
    opposite = "representation" if side == "source" else "source"
    texts = app.config["FIXTURE_IDS"]
    group = str(uuid.uuid4())
    payload["issues"] = [
        span_payload(texts[side], side, label, group=group),
        span_payload(texts[opposite], opposite, group=group),
    ]
    rejected = client.put(endpoint(assignment_id), json=payload, headers=token)
    assert rejected.status_code == 400 and "Only Contradictory" in rejected.json["message"]

@pytest.mark.parametrize(("side", "label"), [
    ("representation", "incorrect"), ("representation", "missing"),
    ("representation", "supported"), ("source", "unsupported"),
])
def test_labels_are_specific_to_the_text_pane(app, client, login, assignment_id, payload, side, label):
    token = headers(login())
    payload["issues"] = [span_payload(app.config["FIXTURE_IDS"][side], side, label)]
    assert client.put(endpoint(assignment_id), json=payload, headers=token).status_code == 400

def test_stale_save_does_not_overwrite(client, login, assignment_id, payload):
    token = login()
    payload["comment"] = "First tab"
    assert client.put(endpoint(assignment_id), json=payload, headers=headers(token)).status_code == 200
    payload["comment"] = "Stale tab"
    assert client.put(endpoint(assignment_id), json=payload, headers=headers(token)).status_code == 409
    assert client.get(f"/api/assignments/{assignment_id}").json["comment"] == "First tab"

def test_correct_review_submits_without_spans_and_retries_safely(app, client, login, assignment_id, payload):
    token = login()
    payload.update(rating=5, submission_token=str(uuid.uuid4()))
    response = client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token))
    assert response.status_code == 200, response.json
    assert response.json["submitted"]
    again = client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token))
    assert again.json["revision"] == response.json["revision"]
    assert client.put(endpoint(assignment_id), json=payload, headers=headers(token)).status_code == 409
    with Session(app.extensions["annotation_engine"]) as session:
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 1

@pytest.mark.parametrize("patch", [
    {"rating": True}, {"rating": 6}, {"rating": 0}, {"revision": True},
    {"content_hash": "changed"}, {"cannot_assess": "yes"},
    {"issues": [None]}, {"issues": "wrong"},
])
def test_invalid_payload_rejected(client, login, assignment_id, payload, patch):
    token = login()
    payload.update(patch)
    result = client.put(endpoint(assignment_id), json=payload, headers=headers(token))
    assert result.status_code in (400, 409)
    assert client.get(f"/api/assignments/{assignment_id}").json["revision"] == 0

def test_cannot_assess_requires_reason(client, login, assignment_id, payload):
    token = login()
    payload.update(cannot_assess=True, submission_token=str(uuid.uuid4()))
    assert client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token)).status_code == 400
    payload["comment"] = "The source needs context."
    assert client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token)).status_code == 200

def test_corrupt_quote_and_invalid_side_rejected(client, login, assignment_id, payload):
    token = login()
    issue = dict(id=str(uuid.uuid4()), side="source", start=0, end=6,
                 quote="WRONG!", label="missing", comment="", link_group=None)
    payload["issues"] = [issue]
    assert client.put(endpoint(assignment_id), json=payload, headers=headers(token)).status_code == 400
    issue.update(quote="Before", side=[])
    assert client.put(endpoint(assignment_id), json=payload, headers=headers(token)).status_code == 400

def test_exclusion_preserves_saved_review(app, client, login, assignment_id, payload):
    token = login()
    assert client.put(endpoint(assignment_id), json=payload, headers=headers(token)).status_code == 200
    with Session(app.extensions["annotation_engine"]) as session:
        item = session.get(ReviewItem, app.config["FIXTURE_IDS"]["item"])
        item.disposition, item.disposition_reason = "excluded", "Not in this demo batch"
        session.commit()
    assert client.get(f"/api/assignments/{assignment_id}").status_code == 404
    with Session(app.extensions["annotation_engine"]) as session:
        assert session.get(Review, assignment_id).revision == 1

def test_reopen_preserves_submission_and_requires_admin(app, client, login, assignment_id, payload):
    from werkzeug.exceptions import Forbidden
    token = login()
    payload.update(rating=4, submission_token=str(uuid.uuid4()))
    assert client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token)).status_code == 200
    with Session(app.extensions["annotation_engine"]) as session:
        assignment = session.get(Assignment, assignment_id)
        reviewer = session.get(User, app.config["FIXTURE_IDS"]["users"]["reviewer"])
        with pytest.raises(Forbidden):
            reopen_review(session, assignment, reviewer)
        admin = session.get(User, app.config["FIXTURE_IDS"]["users"]["admin"])
        reopen_review(session, assignment, admin)
    result = client.get(f"/api/assignments/{assignment_id}").json
    assert result["submitted"] is False and result["revision"] == 2 and result["rating"] == 4
    with Session(app.extensions["annotation_engine"]) as session:
        history = list(session.scalars(select(AuditEvent).order_by(AuditEvent.created_at)))
        assert [event.action for event in history] == ["submitted", "reopened"]
        assert history[0].payload["submitted"] is True

def test_inactive_account_loses_existing_session(app, client, login):
    login()
    with Session(app.extensions["annotation_engine"]) as session:
        session.get(User, app.config["FIXTURE_IDS"]["users"]["reviewer"]).active = False
        session.commit()
    assert client.get("/api/session").status_code == 401

def test_demo_seed_is_idempotent(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["seed-demo", "--annotator", "reviewer"])
    assert result.exit_code == 0, result.output
    with Session(app.extensions["annotation_engine"]) as session:
        before = session.scalar(select(func.count()).select_from(Assignment))
    assert runner.invoke(args=["seed-demo", "--annotator", "reviewer"]).exit_code == 0
    with Session(app.extensions["annotation_engine"]) as session:
        assert session.scalar(select(func.count()).select_from(Assignment)) == before


def test_submission_token_reuse_on_another_assignment_returns_conflict(app, client, login, assignment_id, payload):
    token = login()
    payload.update(rating=5, submission_token=str(uuid.uuid4()))
    assert client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token)).status_code == 200
    with Session(app.extensions["annotation_engine"], expire_on_commit=False) as session:
        original = session.get(ReviewItem, app.config["FIXTURE_IDS"]["item"])
        item = ReviewItem(document_id=original.document_id, title="Another item", position=1,
                          source_text=original.source_text, representation_text=original.representation_text,
                          content_hash=original.content_hash)
        session.add(item)
        session.flush()
        second = Assignment(item_id=item.id, user_id=app.config["FIXTURE_IDS"]["users"]["reviewer"])
        session.add(second)
        session.commit()
        second_id = second.id
    response = client.post(endpoint(second_id, "submit"), json=payload, headers=headers(token))
    assert response.status_code == 409
    assert client.get(f"/api/assignments/{second_id}").json["revision"] == 0


def test_reopening_a_stale_instance_cannot_duplicate_history(app, client, login, assignment_id, payload):
    from werkzeug.exceptions import Conflict
    token = login()
    payload.update(rating=5, submission_token=str(uuid.uuid4()))
    assert client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token)).status_code == 200
    engine = app.extensions["annotation_engine"]
    with Session(engine) as first, Session(engine) as second:
        one = first.get(Assignment, assignment_id)
        stale = second.get(Assignment, assignment_id)
        assert stale.status == "submitted"
        admin_id = app.config["FIXTURE_IDS"]["users"]["admin"]
        reopen_review(first, one, first.get(User, admin_id))
        with pytest.raises(Conflict):
            reopen_review(second, stale, second.get(User, admin_id))
        second.rollback()
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "reopened")) == 1


def test_reopen_refreshes_a_preloaded_review_after_resubmission(app, client, login, assignment_id, payload):
    token = login()
    payload.update(rating=5, submission_token=str(uuid.uuid4()))
    assert client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token)).status_code == 200
    engine = app.extensions["annotation_engine"]
    with Session(engine) as stale_session, Session(engine) as first_session:
        stale = stale_session.get(Assignment, assignment_id)
        assert stale.review.rating == 5 and stale.review.revision == 1
        admin_id = app.config["FIXTURE_IDS"]["users"]["admin"]
        first = first_session.get(Assignment, assignment_id)
        reopen_review(first_session, first, first_session.get(User, admin_id))
        payload.update(rating=2, revision=2, submission_token=str(uuid.uuid4()))
        assert client.post(endpoint(assignment_id, "submit"), json=payload, headers=headers(token)).status_code == 200
        reopen_review(stale_session, stale, stale_session.get(User, admin_id))
        assert stale.review.rating == 2 and stale.review.revision == 4
    with Session(engine) as session:
        latest = session.scalar(select(AuditEvent).where(AuditEvent.action == "reopened").order_by(AuditEvent.created_at.desc()))
        assert latest.payload["rating"] == 2 and latest.payload["revision"] == 3
