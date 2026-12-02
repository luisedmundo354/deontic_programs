"""Independent language drafts use the original transactional save contract."""
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from lift_annotations.models import AuditEvent
from lift_annotations.preparation.actions import save_code
from lift_annotations.preparation.models import PreparationUnit, UnitCodeDraft
from lift_annotations.preparation.package import Conflict, digest


def path(prepared, language="l4"):
    return f"/api/admin/preparation/units/{prepared['unit']}/code/{language}"


def put(client, token, url, code, revision=0, unit_revision=0):
    return client.put(url, headers={"X-CSRFToken": token}, json={
        "unit_revision": unit_revision, "revision": revision, "code_text": code,
    })


def test_access_csrf_and_invalid_identity(client, login, prepared):
    url = path(prepared)
    assert client.get(url).status_code == 401
    token = login("reviewer")
    assert client.get(url).status_code == 403
    assert put(client, token, url, "code").status_code == 403
    token = login("admin")
    assert put(client, "invalid", url, "code").status_code == 400
    assert client.get(url + "-unknown").status_code == 404
    assert client.get("/api/admin/preparation/units/missing/code/l4").status_code == 404


def test_languages_unicode_blank_noop_and_audit(app, client, login, prepared):
    token = login("admin")
    l4, scasp = path(prepared), path(prepared, "scasp")
    original_scasp = client.get(scasp).json
    code = '\nDECLARE 🛩️ & <script>alert("code")</script>\r\n\tflight'
    saved = put(client, token, l4, code)
    assert saved.status_code == 200
    assert saved.json["revision"] == 1 and saved.json["code_hash"] == digest(code)
    assert client.get(l4).json["code_text"] == code
    assert client.get(scasp).json == original_scasp
    assert put(client, token, scasp, "flies(Aircraft).").status_code == 200
    assert client.get(l4).json["code_text"] == code
    assert put(client, token, l4, code, revision=1).json == saved.json
    assert put(client, token, l4, "", revision=1).json["alignment_status"] == "empty"
    assert client.get(scasp).json["code_text"] == "flies(Aircraft)."
    with Session(app.extensions["annotation_engine"]) as session:
        events = list(session.scalars(select(AuditEvent).where(
            AuditEvent.action == "preparation_code_saved").order_by(AuditEvent.created_at)))
        assert len(events) == 3
        assert events[0].payload["after"]["code_text"] == code
        assert events[-1].payload["before"]["code_text"] == code
        assert events[-1].payload["after"]["code_text"] == ""


def test_saved_verbalization_is_preserved_and_marked_stale(app, client, login, prepared):
    with Session(app.extensions["annotation_engine"]) as session:
        session.add(UnitCodeDraft(
            unit_id=prepared["unit"], language="l4", code_text="old", code_hash=digest("old"),
            revision=1, source_unit_revision=0, verbalization_text="Existing 🛩️ output\r\n",
            verbalization_code_hash=digest("old"), verbalization_unit_revision=0,
            generator_version="historical", vocabulary_version="v1",
        ))
        session.commit()
    token = login("admin")
    before = client.get(path(prepared)).json
    assert before["verbalization"]["status"] == "current"
    saved = put(client, token, path(prepared), "new", revision=1)
    assert saved.status_code == 200
    expected = before["verbalization"] | {"status": "stale"}
    assert saved.json["verbalization"] == expected


def test_stale_code_boundaries_and_disabled_units_reject_without_writes(app, client, login, prepared):
    token = login("admin")
    url = path(prepared)
    assert put(client, token, url, "first").status_code == 200
    assert put(client, token, url, "stale").status_code == 409
    assert client.get(url).json["code_text"] == "first"
    with Session(app.extensions["annotation_engine"]) as session:
        unit = session.get(PreparationUnit, prepared["unit"])
        unit.revision = 1
        session.commit()
    assert put(client, token, url, "stale boundary", revision=1).status_code == 409
    assert put(client, token, url, "first", revision=1, unit_revision=1).status_code == 200
    with Session(app.extensions["annotation_engine"]) as session:
        unit = session.get(PreparationUnit, prepared["unit"])
        unit.active, unit.start, unit.end = False, None, None
        session.commit()
    assert put(client, token, url, "disabled", revision=2, unit_revision=1).status_code == 409
    assert client.get(url).json["code_text"] == "first"


@pytest.mark.parametrize("change", [
    {"code_text": "x" * 200001}, {"code_text": "bad\x00text"}, {"code_text": None},
    {"revision": True}, {"unit_revision": -1}, {"verbalization_text": "forged output"},
])
def test_invalid_payload_does_not_create_draft(app, client, login, prepared, change):
    token = login("admin")
    data = {"unit_revision": 0, "revision": 0, "code_text": "draft"} | change
    assert client.put(path(prepared), json=data, headers={"X-CSRFToken": token}).status_code == 400
    with Session(app.extensions["annotation_engine"]) as session:
        assert not list(session.scalars(select(UnitCodeDraft)))


def test_competing_code_saves_share_original_lock_order(app, prepared):
    engine = app.extensions["annotation_engine"]
    body = {"unit_revision": 0, "revision": 0, "code_text": "first"}
    with Session(engine) as first, Session(engine) as second:
        save_code(first, None, prepared["unit"], "l4", body)
        second.execute(text("SET LOCAL lock_timeout='100ms'"))
        with pytest.raises(OperationalError):
            save_code(second, None, prepared["unit"], "l4", body)
        second.rollback()
        first.commit()
        with pytest.raises(Conflict):
            save_code(second, None, prepared["unit"], "l4", body)
        second.rollback()
