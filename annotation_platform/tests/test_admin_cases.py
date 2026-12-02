"""Exercise the administrator's case editor and independent verdict."""

import pytest
from sqlalchemy.orm import Session

from lift_annotations.models import FactualCase


CASE_URL = "/admin/cases/lift-recency-001"
CASE_CONTENT = {"facts": "Original <script>alert(1)</script>\nA second line.", "query": "Did both pass?", "label": "yes"}
ABSTENTION = {"label": None, "ambiguous": True, "abstained": True, "confidence": None}


@pytest.fixture
def saved_case(app):
    with Session(app.extensions["annotation_engine"]) as session:
        session.add(FactualCase(id="lift-recency-001", **CASE_CONTENT, llm_review=ABSTENTION))
        session.commit()


def test_case_pages_require_administrator_and_escape_text(client, login, saved_case):
    for path in ("/admin/cases", CASE_URL):
        assert client.get(path).status_code == 302
    token = login()
    for path in ("/admin/cases", CASE_URL):
        assert client.get(path).status_code == 403
    for action in ("save", "readiness"):
        assert client.post(f"{CASE_URL}/{action}", data={"csrf_token": token}).status_code == 403
    login("admin")
    assert CASE_URL in client.get("/admin/cases").text
    response = client.get(CASE_URL)
    assert response.status_code == 200
    assert "Last verifier judgment" in response.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response.text
    assert "<script>alert(1)</script>" not in response.text
    assert client.get("/admin/cases/unknown").status_code == 404
    assert client.post(f"{CASE_URL}/save", data=CASE_CONTENT).status_code == 400


def test_readiness_and_edits_preserve_the_verdict(app, client, login, saved_case):
    form = {"csrf_token": login("admin"), **CASE_CONTENT}
    assert client.post(f"{CASE_URL}/readiness", data={**form, "readiness": "ready"}).status_code == 302
    assert "Return to Draft" in client.get(CASE_URL).text

    browser_form = {**form, "facts": form["facts"].replace("\n", "\r\n")}
    assert client.post(f"{CASE_URL}/save", data=browser_form).status_code == 302
    assert "Return to Draft" in client.get(CASE_URL).text

    changed = {**form, "facts": "Edited narrative", "query": "New question?", "label": "no"}
    unsaved_action = client.post(f"{CASE_URL}/readiness", data={**changed, "readiness": "draft"})
    assert unsaved_action.status_code == 400
    assert "Save your edits" in unsaved_action.text and changed["facts"] in unsaved_action.text
    assert "Return to Draft" in client.get(CASE_URL).text

    assert client.post(f"{CASE_URL}/save", data={**changed, "llm_review": "forged"}).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        case_record = session.get(FactualCase, "lift-recency-001")
        assert case_record.content() == {name: changed[name] for name in CASE_CONTENT}
        assert case_record.ready is False
        assert case_record.llm_review == ABSTENTION
    assert client.post(f"{CASE_URL}/readiness", data={**changed, "readiness": "ready"}).status_code == 302
    assert client.post(f"{CASE_URL}/readiness", data={**changed, "readiness": "draft"}).status_code == 302
    assert "Mark Ready" in client.get(CASE_URL).text


@pytest.mark.parametrize("changes", [{"facts": " "}, {"query": " "}, {"label": "maybe"}])
def test_case_editor_rejects_invalid_fields(client, login, saved_case, changes):
    response = client.post(f"{CASE_URL}/save", data={"csrf_token": login("admin"), **CASE_CONTENT, **changes})
    assert response.status_code == 400
    assert "role=\"alert\"" in response.text
