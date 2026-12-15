"""Authorization, evidence bindings and native-rule parity for the Step 4 pilot."""

import json
import re

from sqlalchemy.orm import Session

from lift_annotations.models import User
from lift_annotations.uscis_checklist_data import load_checklist
from lift_annotations.uscis_checklist_reviews import UscisChecklistReview
from lift_annotations.uscis_checklist_rules import evaluate_checklist


ROOT_URL = "/admin/uscis/checklists"
FEBRUARY = "FEB212024_01C6101"
DECEMBER = "DEC202024_01C6101"
DECEMBER_URL = f"{ROOT_URL}/{DECEMBER}"
PLACEMENT = "dependency_or_placement_requirement_satisfied"
DEPENDENCY = "court_declared_dependency_under_state_law"
CUSTODY = "court_ordered_qualifying_custody_under_state_law"
DECEMBER_QUOTE = "finding her dependent on the court under 42 Pa.C.S. § 6302"


def boot_data(response):
    script = re.search(r'id="uscis-checklist-data" type="application/json">(.*?)</script>', response.text, re.S)
    return json.loads(script.group(1))


def source_review(case_number=DECEMBER, element_id=DEPENDENCY, quote=DECEMBER_QUOTE, status="supported"):
    case = load_checklist()["cases"][case_number]
    start = case["narrative"].index(quote)
    return {
        "revision": 0,
        "content_hash": case["content_hash"],
        "element_reviews": {element_id: {
            "status": status,
            "passages": [{"start_offset": start, "end_offset": start + len(quote)}],
            "rationale": "Read the original court findings.",
        }},
    }


def test_only_administrators_can_open_the_two_source_checklists(client, login):
    for path in (ROOT_URL, DECEMBER_URL, f"{DECEMBER_URL}/comparison"):
        assert client.get(path).status_code == 302
    token = login("reviewer")
    for path in (ROOT_URL, DECEMBER_URL, f"{DECEMBER_URL}/comparison"):
        assert client.get(path).status_code == 403
    assert client.put(DECEMBER_URL, json=source_review(), headers={"X-CSRFToken": token}).status_code == 403
    assert client.get("/static/fixtures/uscis_sij_checklist.json").status_code == 404

    login("admin")
    index = client.get(ROOT_URL)
    assert index.status_code == 200
    for case_number in (DECEMBER, FEBRUARY):
        assert f'href="{ROOT_URL}/{case_number}"' in index.text
        page = client.get(f"{ROOT_URL}/{case_number}")
        assert page.status_code == 200
        assert 'type="checkbox"' in page.text
        assert 'historical_appeal_disposition' not in page.text
        assert 'prolog_reference' not in page.text
        assert not boot_data(page)["element_reviews"]
    assert client.get(f"{ROOT_URL}/APR222024_03C6101").status_code == 404


def test_save_reopen_and_compare_exact_source_evidence(client, login):
    token = login("admin")
    payload = source_review()
    assert client.put(DECEMBER_URL, json=payload).status_code == 400
    response = client.put(DECEMBER_URL, json=payload, headers={"X-CSRFToken": token})
    assert response.status_code == 200
    assert response.json == {"revision": 1, "element_reviews": payload["element_reviews"]}

    reopened = boot_data(client.get(DECEMBER_URL))
    assert reopened["revision"] == 1
    assert reopened["element_reviews"] == payload["element_reviews"]
    evidence_count = sum(not element["routes"] for element in load_checklist()["elements"].values())
    assert f"1 of {evidence_count}" in client.get(ROOT_URL).text
    comparison = client.get(f"{DECEMBER_URL}/comparison")
    assert comparison.status_code == 200
    assert DECEMBER_QUOTE in comparison.text
    assert "Read the original court findings." in comparison.text
    assert "Historical decision" in comparison.text and "Abstain" in comparison.text


def test_review_validation_and_stale_saves_preserve_saved_judgments(client, login):
    token = login("admin")
    headers = {"X-CSRFToken": token}
    payload = source_review()
    assert client.put(DECEMBER_URL, json=payload, headers=headers).status_code == 200
    stale = client.put(DECEMBER_URL, json=payload, headers=headers)
    assert stale.status_code == 409
    assert "another tab" in stale.json["message"]

    payload["revision"] = 1
    valid_review = payload["element_reviews"][DEPENDENCY]
    for invalid in (
        {PLACEMENT: valid_review},
        {DEPENDENCY: {**valid_review, "passages": []}},
        {DEPENDENCY: {**valid_review, "passages": [{"start_offset": -1, "end_offset": 5}]}},
        {DEPENDENCY: {**valid_review, "status": "accepted"}},
    ):
        response = client.put(DECEMBER_URL, json={**payload, "element_reviews": invalid}, headers=headers)
        assert response.status_code == 400
        assert response.json["message"]
    stale_content = client.put(DECEMBER_URL, json={**payload, "content_hash": "a" * 64}, headers=headers)
    assert stale_content.status_code == 409
    assert boot_data(client.get(DECEMBER_URL))["element_reviews"] == payload["element_reviews"]


def test_each_administrator_review_is_private_to_its_owner(app, client, login):
    token = login("admin")
    payload = source_review()
    assert client.put(DECEMBER_URL, json=payload, headers={"X-CSRFToken": token}).status_code == 200
    with Session(app.extensions["annotation_engine"]) as session:
        second_administrator = session.get(User, app.config["FIXTURE_IDS"]["users"]["reviewer"])
        second_administrator.role = "admin"
        session.commit()
    token = login("reviewer")
    assert not boot_data(client.get(DECEMBER_URL))["element_reviews"]
    assert "Save a checklist review" in client.get(f"{DECEMBER_URL}/comparison").text
    payload["element_reviews"][DEPENDENCY]["status"] = "contradicted"
    assert client.put(DECEMBER_URL, json=payload, headers={"X-CSRFToken": token}).status_code == 200
    with Session(app.extensions["annotation_engine"]) as session:
        review = session.get(UscisChecklistReview, (DECEMBER, app.config["FIXTURE_IDS"]["users"]["admin"]))
        assert review.element_reviews[DEPENDENCY]["status"] == "supported"


def test_reused_rule_results_and_native_proofs_agree():
    checklist = load_checklist()
    for case in checklist["cases"].values():
        reference = case["prolog_reference"]["elements"]
        expected = {
            element_id: result["evidence_status"].replace("unresolved", "insufficient_evidence")
            for element_id, result in reference.items()
        }
        evidence = {
            element_id: {"status": expected[element_id], "passages": [], "rationale": ""}
            for element_id, element in checklist["elements"].items() if not element["routes"]
        }
        assert evaluate_checklist(checklist, evidence)["element_statuses"] == expected

    reviews = source_review()["element_reviews"]
    assert evaluate_checklist(checklist, reviews)["element_statuses"][PLACEMENT] == "supported"
    reviews[CUSTODY] = {**reviews[DEPENDENCY], "status": "contradicted"}
    assert evaluate_checklist(checklist, reviews)["element_statuses"][PLACEMENT] == "supported"
    reviews[DEPENDENCY]["status"] = "contradicted"
    assert evaluate_checklist(checklist, reviews)["element_statuses"][PLACEMENT] == "contradicted"
    del reviews[DEPENDENCY]
    assert evaluate_checklist(checklist, reviews)["element_statuses"][PLACEMENT] == "pending"
