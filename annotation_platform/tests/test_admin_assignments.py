"""Overlap targets, inclusion, and administrative assignment changes."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from lift_annotations.models import Assignment, AuditEvent, Review, ReviewItem, User


def add_item(app, title="Another item", disposition="included"):
    with Session(app.extensions["annotation_engine"], expire_on_commit=False) as session:
        original = session.get(ReviewItem, app.config["FIXTURE_IDS"]["item"])
        item = ReviewItem(
            document_id=original.document_id, title=title, position=1,
            source_text="Test rule.", representation_text="Prepared meaning.",
            content_hash="b" * 64, disposition=disposition,
            disposition_reason="Outside this batch" if disposition != "included" else "",
        )
        session.add(item)
        session.commit()
        return item.id, item.document_id


def test_batch_default_overlap_is_balanced_and_idempotent(app, client, login):
    first_id, document_id = add_item(app)
    second_id, _ = add_item(app, "Third item")
    token = login("admin")
    ids = app.config["FIXTURE_IDS"]["users"]
    data = {"csrf_token": token, "document_id": document_id,
            "user_ids": [ids["reviewer"], ids["other"]]}
    assert client.post("/admin/assignments", data=data).status_code == 302
    assert client.post("/admin/assignments", data=data).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        rows = list(session.scalars(select(Assignment)))
        assert len(rows) == 6
        for item_id in (app.config["FIXTURE_IDS"]["item"], first_id, second_id):
            assert {row.user_id for row in rows if row.item_id == item_id} == {
                ids["reviewer"], ids["other"]
            }
        assert len(list(session.scalars(select(AuditEvent)))) == 4


def test_individual_override_does_not_assign_other_items(app, client, login):
    item_id, _ = add_item(app)
    untouched, _ = add_item(app, "Leave this item")
    token = login("admin")
    user_id = app.config["FIXTURE_IDS"]["users"]["reviewer"]
    response = client.post("/admin/assignments", data={
        "csrf_token": token, "item_ids": [item_id, item_id],
        "user_ids": [user_id, user_id], "target_count": "1",
    })
    assert response.status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        assert session.scalar(select(Assignment).where(Assignment.item_id == item_id)).user_id == user_id
        assert session.scalar(select(Assignment).where(Assignment.item_id == untouched)) is None


def test_insufficient_pool_rolls_back_partial_batch(app, client, login):
    item_id, document_id = add_item(app)
    token = login("admin")
    response = client.post("/admin/assignments", data={
        "csrf_token": token, "document_id": document_id,
        "user_ids": [app.config["FIXTURE_IDS"]["users"]["admin"]], "target_count": "3",
    })
    assert response.status_code == 400
    with Session(app.extensions["annotation_engine"]) as session:
        # The first item can reach three, but the second cannot: neither change commits.
        assert len(list(session.scalars(select(Assignment)))) == 2
        assert session.scalar(select(Assignment).where(Assignment.item_id == item_id)) is None
        assert not list(session.scalars(select(AuditEvent)))


def test_excluded_items_are_not_assigned_and_require_reason(app, client, login):
    item_id, document_id = add_item(app)
    excluded, _ = add_item(app, "Excluded item", "excluded")
    token = login("admin")
    path = f"/admin/items/{item_id}/disposition"
    assert client.post(path, data={
        "csrf_token": token, "disposition": "excluded", "reason": " "
    }).status_code == 400
    assert client.post(path, data={
        "csrf_token": token, "disposition": "excluded", "reason": "Outside this batch"
    }).status_code == 302
    data = {"csrf_token": token, "document_id": document_id,
            "user_ids": list(app.config["FIXTURE_IDS"]["users"].values())}
    assert client.post("/admin/assignments", data=data).status_code == 302
    data.pop("document_id")
    data["item_ids"] = [excluded]
    assert client.post("/admin/assignments", data=data).status_code == 400
    with Session(app.extensions["annotation_engine"]) as session:
        assert len(list(session.scalars(select(Assignment)))) == 2


def test_inactive_pending_work_is_replaced_but_inactive_submissions_count(app, client, login):
    from lift_annotations.models import now
    ids = app.config["FIXTURE_IDS"]
    with Session(app.extensions["annotation_engine"]) as session:
        session.get(User, ids["users"]["other"]).active = False
        session.commit()
    token = login("admin")
    data = {"csrf_token": token, "item_ids": [ids["item"]],
            "user_ids": [ids["users"]["admin"]]}
    assert client.post("/admin/assignments", data=data).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        other = session.get(Assignment, ids["assignments"]["other"])
        other.status = "submitted"
        session.add(Review(assignment_id=other.id, rating=5, submitted_at=now(), revision=1))
        admin_row = session.scalar(select(Assignment).where(Assignment.user_id == ids["users"]["admin"]))
        admin_row.status = "withdrawn"
        session.commit()
    assert client.post("/admin/assignments", data=data).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        admin_row = session.scalar(select(Assignment).where(Assignment.user_id == ids["users"]["admin"]))
        assert admin_row.status == "withdrawn"


def test_withdraw_defer_and_restore_preserve_draft(app, client, login, payload, assignment_id):
    token = login()
    payload["comment"] = "Keep this judgment."
    assert client.put(f"/api/assignments/{assignment_id}/draft", json=payload,
                      headers={"X-CSRFToken": token}).status_code == 200
    token = login("admin")
    path = f"/admin/assignments/{assignment_id}/status"
    for action, expected in (("defer", "deferred"), ("resume", "in_progress"),
                             ("withdraw", "withdrawn"), ("resume", "in_progress")):
        assert client.post(path, data={"csrf_token": token, "action": action}).status_code == 302
        with Session(app.extensions["annotation_engine"]) as session:
            assert session.get(Assignment, assignment_id).status == expected
            assert session.get(Review, assignment_id).comment == "Keep this judgment."
            assert session.get(Review, assignment_id).revision == 1


def test_batch_restores_same_withdrawn_assignment(app, client, login, assignment_id):
    ids = app.config["FIXTURE_IDS"]
    token = login("admin")
    assert client.post(f"/admin/assignments/{assignment_id}/status", data={
        "csrf_token": token, "action": "withdraw"
    }).status_code == 302
    assert client.post("/admin/assignments", data={
        "csrf_token": token, "item_ids": [ids["item"]],
        "user_ids": [ids["users"]["reviewer"]],
    }).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        assert len(list(session.scalars(select(Assignment)))) == 2
        assert session.get(Assignment, assignment_id).status == "assigned"


def test_invalid_assignment_scope_does_not_mutate(app, client, login):
    token = login("admin")
    ids = app.config["FIXTURE_IDS"]
    with Session(app.extensions["annotation_engine"]) as session:
        document_id = session.get(ReviewItem, ids["item"]).document_id
    base = {"csrf_token": token, "user_ids": [ids["users"]["reviewer"]]}
    for extra in ({}, {"item_ids": [ids["item"]], "document_id": document_id},
                  {"item_ids": [ids["item"]], "target_count": "0"},
                  {"item_ids": [ids["item"]], "target_count": "1.5"},
                  {"item_ids": [ids["item"]], "user_ids": ["unknown"]}):
        assert client.post("/admin/assignments", data={**base, **extra}).status_code == 400
