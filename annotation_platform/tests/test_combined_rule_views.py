"""Combined working rules, read-only originals, numbering, and portable provenance."""
import json
import re

from sqlalchemy.orm import Session

from lift_annotations.preparation.actions import get_rule
from lift_annotations.preparation.combinations import combine_rules
from lift_annotations.preparation.data import rule_data
from lift_annotations.rule_labels import preparation_indices, source_reference


def apply_combination(app, manifest):
    with Session(app.extensions["annotation_engine"]) as session:
        combine_rules(session, None, manifest, apply=True)
        session.commit()
    return manifest["groups"][0]


def test_working_lists_and_numbering_exclude_superseded_originals(app, client, login, combination_manifest):
    group = apply_combination(app, combination_manifest)
    login("admin")
    for path in ("/admin/rules", "/admin/units", "/admin/rules?disposition=included", "/admin/units?disposition=all"):
        page = client.get(path)
        assert page.status_code == 200
        assert f'/admin/rules/{group["rule_id"]}/units' in page.text
        for component in group["components"]:
            assert f'/admin/rules/{component["rule_id"]}/units' not in page.text
    with Session(app.extensions["annotation_engine"]) as session:
        combined = get_rule(session, group["rule_id"])
        originals = [get_rule(session, row["rule_id"]) for row in group["components"]]
        assert preparation_indices(session, [combined, *originals]) == {combined.id: 1}
    assert source_reference("1.1–1.2") == "Source §§1.1–1.2"


def test_original_pages_preserve_inspection_and_block_stale_writes(app, client, login, combination_manifest):
    group = apply_combination(app, combination_manifest)
    token = login("admin")
    with Session(app.extensions["annotation_engine"]) as session:
        original = get_rule(session, group["components"][0]["rule_id"])
        original_id, unit_id, original_text = original.id, original.units[0].id, original.text
        data = rule_data(original)
    page = client.get(f"/admin/rules/{original_id}/units")
    assert page.status_code == 200 and "This original passage is read-only" in page.text
    assert 'id="unit-editor"' not in page.text and "Save all units" not in page.text
    assert f'/admin/rules/{group["rule_id"]}/units' in page.text
    code = client.get(f"/admin/units/{unit_id}/code")
    boot = json.loads(re.search(r'<script id="unit-code-data" type="application/json">(.*?)</script>', code.text, re.S).group(1))
    assert boot["active"] is False and original_text == boot["texts"]["unit-source-excerpt"]
    response = client.put(f"/api/admin/preparation/rules/{original_id}/units", json=data,
                          headers={"X-CSRFToken": token})
    assert response.status_code == 409 and "combined" in response.json["message"]
    response = client.put(f"/api/admin/preparation/units/{unit_id}/code/l4",
                          json={"unit_revision": 0, "revision": 0, "code_text": "must_not_save"},
                          headers={"X-CSRFToken": token})
    assert response.status_code == 409
    login()
    assert client.get(f"/admin/rules/{original_id}/units").status_code == 403


def test_combined_editor_and_export_preserve_complete_component_mapping(app, client, login, combination_manifest):
    group = apply_combination(app, combination_manifest)
    login("admin")
    page = client.get(f'/admin/rules/{group["rule_id"]}/units')
    assert page.status_code == 200 and "Save all units" in page.text
    assert "&lt;script&gt;" in page.text and "<script>alert(" not in page.text
    for component in group["components"]:
        assert f'/admin/rules/{component["rule_id"]}/units' in page.text
    boot = json.loads(re.search(r'<script id="unit-editor-data" type="application/json">(.*?)</script>', page.text, re.S).group(1))
    active = [unit for unit in boot["rule"]["units"] if unit["active"]]
    assert len(active) == 1 and active[0]["start"] == 0 and active[0]["end"] == len(boot["text"])
    exported = client.get("/admin/units/export.json")
    assert exported.json["schema_version"] == 2
    assert exported.json["current_rule_ids"] == [group["rule_id"]]
    assert len(exported.json["rules"]) == 3
    combined = next(rule for rule in exported.json["rules"] if rule["id"] == group["rule_id"])
    assert combined["combination"]["components"] == group["components"]
    assert all(rule["superseded_by_id"] == group["rule_id"] for rule in exported.json["rules"] if rule != combined)
    assert "preparation-v2.json" in exported.headers["Content-Disposition"]
    assert client.get("/admin/exports/json").json["schema_version"] == 1
