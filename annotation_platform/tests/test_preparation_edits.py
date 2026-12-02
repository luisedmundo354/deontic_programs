"""Atomic unit definitions and preserved independently editable representations."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from lift_annotations.models import AuditEvent
from lift_annotations.preparation.models import UnitCodeDraft
from lift_annotations.preparation.package import digest


def urls(prepared):
    return (f"/api/admin/preparation/rules/{prepared['rule']}/units",
            f"/api/admin/preparation/units/{prepared['unit']}/code/")


def unit_payload(client, path):
    data = client.get(path).json
    return {key: data[key] for key in ("revision", "text_hash", "disposition", "disposition_reason")} | {
        "units": [{key: row[key] for key in ("slot", "active", "start", "end")} for row in data["units"]]
    }


def put(client, token, path, data):
    return client.put(path, json=data, headers={"X-CSRFToken": token})


def test_unicode_overlaps_gaps_and_nonconsecutive_slots_save(client, login, prepared):
    token = login("admin")
    path, _ = urls(prepared)
    payload = unit_payload(client, path)
    payload["units"][0].update(start=7, end=9)
    payload["units"][2].update(active=True, start=7, end=16)
    payload["units"][4].update(active=True, start=9, end=16)
    response = put(client, token, path, payload)
    assert response.status_code == 200
    assert [row["slot"] for row in response.json["units"] if row["active"]] == [1, 3, 5]
    assert client.get(f"/admin/rules/{prepared['rule']}/units").status_code == 200
    assert put(client, token, path, payload).status_code == 409


def test_invalid_slot_save_is_atomic(client, login, prepared):
    token = login("admin")
    path, _ = urls(prepared)
    before = client.get(path).json
    payload = unit_payload(client, path)
    payload["units"][0].update(active=False, start=None, end=None)
    payload["units"][1].update(active=True, start=10000, end=10001)
    assert put(client, token, path, payload).status_code == 400
    assert client.get(path).json == before
    payload = unit_payload(client, path)
    payload.update(disposition="excluded", disposition_reason=" ")
    assert put(client, token, path, payload).status_code == 400
    assert client.get(path).json == before


def representations(client, prepared):
    rule = next(row for row in client.get("/admin/units/export.json").json["rules"] if row["id"] == prepared["rule"])
    return rule["units"][0]["drafts"]


def test_legacy_code_staleness_disable_clear_and_history(app, client, login, prepared):
    token = login("admin")
    path, _ = urls(prepared)
    code = {"l4": "DECLARE aircraft IS A BOOLEAN", "scasp": "flies(Aircraft)."}
    with Session(app.extensions["annotation_engine"]) as session:
        for language, program in code.items():
            session.add(UnitCodeDraft(
                unit_id=prepared["unit"], language=language, code_text=program, code_hash=digest(program),
                revision=1, source_unit_revision=0, verbalization_text="Stored historical generation",
                verbalization_code_hash=digest(program), verbalization_unit_revision=0,
                generator_version="test-generator",
            ))
        session.add(AuditEvent(action="preparation_code_saved", payload={
            "entity": "preparation_unit", "id": prepared["unit"],
            "before": None, "after": {"code_text": code["l4"]},
        }))
        session.commit()
    assert representations(client, prepared)["l4"]["verbalization"]["status"] == "current"
    payload = unit_payload(client, path)
    payload["units"][0]["start"] = 7
    assert put(client, token, path, payload).status_code == 200
    stale = representations(client, prepared)["l4"]
    assert stale["code_text"] == code["l4"] and stale["alignment_status"] == "needs_review"
    assert stale["verbalization"]["status"] == "stale"
    payload = unit_payload(client, path)
    payload["units"][0].update(active=False, start=None, end=None)
    assert put(client, token, path, payload).status_code == 200
    for language in ("l4", "scasp"):
        data = representations(client, prepared)[language]
        assert data["code_text"] == "" and data["verbalization"]["text"] is None
    exported = client.get("/admin/units/export.json").json
    history = exported["history"][-1]["payload"]["before"]["units"][0]["drafts"]
    assert history["l4"]["code_text"] == code["l4"]
    assert history["l4"]["verbalization"]["text"] == "Stored historical generation"
    assert history["scasp"]["code_text"] == "flies(Aircraft)."
    payload = unit_payload(client, path)
    payload["units"][0].update(active=True, start=0, end=6)
    assert put(client, token, path, payload).status_code == 200
    assert representations(client, prepared)["l4"]["code_text"] == ""
    assert "Preparation Code Saved" in client.get(f"/admin/rules/{prepared['rule']}/units").text
    with Session(app.extensions["annotation_engine"]) as session:
        assert len(list(session.scalars(select(AuditEvent)))) == 5


def test_code_save_rejects_verbalization_injection(app, client, login, prepared):
    token = login("admin")
    path, code_path = urls(prepared)
    body = {"unit_revision": 0, "revision": 0, "code_text": "example.", "verbalization_text": "Forged"}
    for language in ("l4", "scasp"):
        assert put(client, token, code_path + language, body).status_code == 400
        assert client.get(code_path + language).status_code == 200
        assert client.get(f"/admin/units/{prepared['unit']}/code").status_code == 200
    payload = unit_payload(client, path)
    payload["code_text"] = "No other code write surface"
    assert put(client, token, path, payload).status_code == 400
    with Session(app.extensions["annotation_engine"]) as session:
        assert not list(session.scalars(select(UnitCodeDraft)))


def test_single_save_and_readonly_reference_boot(client, login, prepared, source_package):
    import json
    import re

    token = login("admin")
    path, _ = urls(prepared)
    payload = unit_payload(client, path)
    payload["units"][0].update(start=17, end=24)
    assert put(client, token, path, payload).status_code == 200
    page = client.get(f"/admin/rules/{prepared['rule']}/units")
    boot = json.loads(re.search(r'<script id="unit-editor-data" type="application/json">(.*?)</script>',
                                page.text, re.S).group(1))
    assert boot["references"][0]["text"] == source_package["encodings"][0]["program_text"]
    assert page.text.count('type="submit"') == 2  # Sign out and the sole editing action.
    assert "Save all units" in page.text and "Copy selection to" not in page.text
    assert "Focus color" not in page.text and "Saved unit code" not in page.text
    assert 'id="unit-code"' not in page.text and "Verbalize" not in page.text
    listing = client.get("/admin/units").text
    assert "Verbalization · missing" in listing and "Code · empty" in listing
    assert "Open code" in listing and "View rule" not in listing


@pytest.mark.parametrize("value", [True, -1, 1.5, "1", None])
def test_boundary_indices_are_integers(client, login, prepared, value):
    token = login("admin")
    path, _ = urls(prepared)
    payload = unit_payload(client, path)
    payload["units"][0]["start"] = value
    assert put(client, token, path, payload).status_code == 400
