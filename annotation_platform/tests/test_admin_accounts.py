"""Account management must never grant annotators project-wide access."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash

from lift_annotations.models import AuditEvent, User

PAGES = ("/admin", "/admin/users", "/admin/assignments", "/admin/items",
         "/admin/exports", "/admin/exports/json", "/admin/exports/csv")
PASSWORD = "Private-test-account-12345"


def test_admin_pages_are_private(app, client, login, assignment_id):
    paths = (*PAGES, f"/admin/reviews/{assignment_id}")
    for path in paths:
        assert client.get(path).status_code == 302
    token = login()
    for path in paths:
        assert client.get(path).status_code == 403
    ids = app.config["FIXTURE_IDS"]
    writes = ("/admin/users", f"/admin/users/{ids['users']['admin']}",
              "/admin/assignments", f"/admin/items/{ids['item']}/disposition",
              f"/admin/assignments/{assignment_id}/status",
              f"/admin/reviews/{assignment_id}/reopen")
    for path in writes:
        assert client.post(path, data={"csrf_token": token}).status_code == 403
    token = login("admin")
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
    for path in writes:
        assert client.post(path, data={}).status_code == 400
    assert client.get("/workspace").location.endswith("/admin/")


def test_create_account_hashes_password_and_audits_without_secrets(app, client, login):
    token = login("admin")
    response = client.post("/admin/users", data={
        "csrf_token": token, "username": "new_person", "role": "annotator",
        "password": PASSWORD, "password_confirm": PASSWORD,
    })
    assert response.status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        user = session.scalar(select(User).where(User.username == "new_person"))
        assert user.role == "annotator" and user.active
        assert user.password_hash != PASSWORD and check_password_hash(user.password_hash, PASSWORD)
        event = session.scalar(select(AuditEvent).where(AuditEvent.action == "user_created"))
        assert event.assignment_id is None and event.payload["id"] == user.id
        assert "password" not in str(event.payload).lower()
    assert PASSWORD not in client.get("/admin/users").text


@pytest.mark.parametrize("changes", [
    {"username": "bad name"}, {"username": "reviewer"}, {"role": "superuser"},
    {"password": "short", "password_confirm": "short"}, {"password_confirm": "different"},
])
def test_invalid_accounts_are_rejected_atomically(app, client, login, changes):
    token = login("admin")
    data = {"csrf_token": token, "username": "new_person", "role": "annotator",
            "password": PASSWORD, "password_confirm": PASSWORD}
    data.update(changes)
    response = client.post("/admin/users", data=data)
    assert response.status_code == 400
    assert PASSWORD not in response.text
    with Session(app.extensions["annotation_engine"]) as session:
        assert len(list(session.scalars(select(User)))) == 3
        assert not list(session.scalars(select(AuditEvent)))


def test_admin_cannot_remove_own_access(app, client, login):
    token = login("admin")
    admin_id = app.config["FIXTURE_IDS"]["users"]["admin"]
    for data in ({"role": "annotator", "active": "yes"},
                 {"role": "admin", "active": "no"}):
        assert client.post(f"/admin/users/{admin_id}", data={
            "csrf_token": token, **data
        }).status_code == 400
    assert client.get("/admin").status_code == 200


def test_role_and_activation_changes_apply_to_existing_sessions(app, client, login):
    token = login("admin")
    user_id = app.config["FIXTURE_IDS"]["users"]["other"]
    path = f"/admin/users/{user_id}"
    assert client.post(path, data={
        "csrf_token": token, "role": "admin", "active": "yes"
    }).status_code == 302
    other_client = app.test_client()
    with other_client.session_transaction() as state:
        state["_user_id"] = user_id
        state["_fresh"] = True
    assert other_client.get("/admin").status_code == 200
    assert client.post(path, data={
        "csrf_token": token, "role": "annotator", "active": "yes"
    }).status_code == 302
    assert other_client.get("/admin").status_code == 403
    assert client.post(path, data={
        "csrf_token": token, "role": "annotator", "active": "no"
    }).status_code == 302
    assert other_client.get("/api/session").status_code == 401
    with Session(app.extensions["annotation_engine"]) as session:
        events = list(session.scalars(select(AuditEvent)))
        assert len(events) == 3
        assert events[-1].payload["before"]["active"] is True
        assert events[-1].payload["after"]["active"] is False
