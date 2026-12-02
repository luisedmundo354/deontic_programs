"""Verified code and coverage remain read-only throughout admin navigation."""

import json
import re

import pytest
from sqlalchemy.orm import Session

from lift_annotations.case_references import (
    VerifiedCaseReference, VerifiedCoverageSource, VerifiedRuleModule, verified_case_content_hash,
)
from lift_annotations.models import FactualCase
from lift_annotations.preparation.combinations import combine_rules
from lift_annotations.preparation.models import PreparationRule
from lift_annotations.preparation.package import digest, stable_id


CASE_ID = "lift-verified-example"
CASE_URL = f"/admin/cases/{CASE_ID}"
CASE_CONTENT = {"facts": "The team checked in at 09:16.", "query": "Was check-in timely?", "label": "no"}
JUDGMENT = {"label": "no", "ambiguous": False, "abstained": False, "confidence": "high"}
FACTS = "🛩️\ncompleted_check_in_seconds(33360)."
PROGRAM = "timely :- check_in_time(T), T #=< 33300.\n% <script>alert(1)</script>"
MODULE_ID = digest(PROGRAM)
MODULE_URL = f"/admin/verified-rule-modules/{MODULE_ID}"


def example(code: str, sentence: str, start: int = 0) -> dict:
    return {"language": "scasp", "artifact_role": "facts", "code_sha256": digest(code),
            "template_version": "test", "clock_origin": "00:00",
            "sentences": [{"text": sentence, "code_spans": [{"start": start, "end": len(code)}]}],
            "diagnostics": []}


@pytest.fixture
def published_case(app, prepared):
    with Session(app.extensions["annotation_engine"]) as session:
        rule = session.get(PreparationRule, prepared["rule"])
        session.add(FactualCase(id=CASE_ID, llm_review=JUDGMENT, **CASE_CONTENT))
        session.flush()
        session.add(VerifiedCaseReference(
            case_id=CASE_ID, corpus_sha256="a" * 64, case_content_sha256=verified_case_content_hash(CASE_CONTENT),
            representations=[{"language": "scasp", "facts": FACTS, "query": "?- timely.",
                              "program": PROGRAM + "\n" + FACTS, "module_ids": [MODULE_ID],
                              "required_check_ids": ["time", "context"], "decision_check_ids": ["time"],
                              "sha256": digest(PROGRAM + "\n" + FACTS),
                              "verbalization": example(FACTS, "Check-in was completed at 09:16.",
                                                       start=FACTS.index("completed"))}],
        ))
        session.add(VerifiedRuleModule(id=MODULE_ID, name="Timing rules", language="scasp", program_text=PROGRAM,
                                      verbalizations=[example(PROGRAM, "Timely follows from the check-in time.")]))
        session.add_all([
            VerifiedCoverageSource(check_id="time", position=1, check_label="Timely check-in", citation="Guide §5",
                                   source_rule_id=rule.id, source_rule_text_sha256=rule.text_hash,
                                   source_unavailable=False, module_ids=[MODULE_ID]),
            VerifiedCoverageSource(check_id="context", position=1, check_label="Authorization", citation="Site-specific term",
                                   source_unavailable=True, module_ids=[]),
        ])
        session.commit()


def test_verified_case_navigation_is_admin_only_and_code_is_escaped(client, login, prepared, published_case):
    for path in (f"{CASE_URL}/code", MODULE_URL):
        assert client.get(path).status_code == 302
    login("reviewer")
    for path in (CASE_URL, f"{CASE_URL}/code", MODULE_URL):
        assert client.get(path).status_code == 403
    login("admin")
    page = client.get(CASE_URL)
    assert page.status_code == 200
    assert f'href="/admin/rules/{prepared["rule"]}/units"' in page.text
    assert f'href="{CASE_URL}/code"' in page.text
    assert "Guide §5" in page.text and "Site-specific term" in page.text
    assert "Decision" in page.text and "Context" in page.text and "Source unavailable" in page.text
    assert "Check-in was completed at 09:16." in page.text
    assert 'href="#facts-scasp-line-2"' in page.text and 'id="facts-scasp-line-2"' in page.text
    assert f'href="{MODULE_URL}"' in client.get(f"/admin/units/{prepared['unit']}/code").text
    for path in (f"{CASE_URL}/code", MODULE_URL):
        page = client.get(path)
        assert page.status_code == 200 and "Timing rules" in page.text
        assert "Timely follows from the check-in time." in page.text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text and "<script>alert(1)</script>" not in page.text
        assert page.headers["Cache-Control"] == "no-store"
    assert client.get("/admin/verified-rule-modules/unknown").status_code == 404


def test_case_changes_keep_verified_attachment_and_judgment(client, login, published_case):
    token = login("admin")
    malformed = client.post(f"{CASE_URL}/save", data={**CASE_CONTENT, "query": " ", "csrf_token": token})
    assert malformed.status_code == 400
    assert "Verified facts and query" in malformed.text
    assert client.post(f"{CASE_URL}/save", data={**CASE_CONTENT, "facts": "Updated.", "csrf_token": token}).status_code == 302
    page = client.get(CASE_URL)
    assert "The case differs from its verified inputs" in page.text and "Verified facts and query" in page.text
    assert "Last verifier judgment" in page.text and "High" in page.text


def test_superseded_citations_and_complete_modules_link_to_current_rule(app, client, login, published_case, combination_manifest):
    group = combination_manifest["groups"][0]
    with Session(app.extensions["annotation_engine"]) as session:
        combine_rules(session, None, combination_manifest, apply=True)
        session.commit()
    login("admin")
    page = client.get(CASE_URL)
    assert "Guide §5" in page.text
    assert f'href="/admin/rules/{group["rule_id"]}/units"' in page.text
    unit_id = stable_id(group["rule_id"], 1)
    unit = client.get(f"/admin/units/{unit_id}/code")
    assert unit.status_code == 200 and f'href="{MODULE_URL}"' in unit.text
    assert f'href="{MODULE_URL}#module-{MODULE_ID}-line-1"' in unit.text


def test_unit_links_follow_saved_active_slots(client, login, prepared):
    token = login("admin")
    editor_url = f"/admin/rules/{prepared['rule']}/units"
    second_unit_url = f"/admin/units/{stable_id(prepared['rule'], 2)}/code"
    assert f'href="/admin/units/{prepared["unit"]}/code"' in client.get(editor_url).text
    assert f'href="{second_unit_url}"' not in client.get(editor_url).text
    assert f'href="{second_unit_url}"' not in client.get("/admin/rules").text
    api_url = f"/api{editor_url.replace('/admin/', '/admin/preparation/', 1)}"
    rule = client.get(api_url).json
    slots = [{key: row[key] for key in ("slot", "active", "start", "end")} for row in rule["units"]]
    slots[0].update(active=False, start=None, end=None)
    slots[1].update(active=True, start=0, end=6)
    payload = {key: rule[key] for key in ("revision", "text_hash", "disposition", "disposition_reason")}
    payload["units"] = slots
    result = client.put(api_url, json=payload, headers={"X-CSRFToken": token})
    assert result.status_code == 200
    for path in (editor_url, "/admin/rules"):
        page = client.get(path)
        assert f'href="{second_unit_url}"' in page.text
        assert f'href="/admin/units/{prepared["unit"]}/code"' not in page.text
    editor = client.get(editor_url)
    boot = json.loads(re.search(r'<script id="unit-editor-data" type="application/json">(.*?)</script>', editor.text, re.S).group(1))
    assert boot["rule"]["units"][1]["active"] is True
