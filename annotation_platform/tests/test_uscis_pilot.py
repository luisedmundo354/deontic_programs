"""The USCIS preview is private and preserves the original pilot narratives."""

from markupsafe import escape

from lift_annotations.uscis_pilot import load_preview


INDEX = "/admin/uscis"
FEBRUARY_CASE = "FEB212024_01C6101"
DECEMBER_CASE = "DEC202024_01C6101"


def test_preview_requires_administrator(client, login):
    protected_paths = (
        INDEX,
        f"{INDEX}/cases/{FEBRUARY_CASE}",
        f"{INDEX}/rules/filing-and-continuity",
    )
    for path in protected_paths:
        response = client.get(path)
        assert response.status_code == 302
        assert response.location.startswith("/login")
    login()
    for path in protected_paths:
        assert client.get(path).status_code == 403
    assert client.get("/static/fixtures/uscis_sij_pilot.json").status_code == 404


def test_admin_can_browse_all_original_narratives_and_rule_maps(client, login):
    login("admin")
    preview = load_preview()
    overview = client.get(INDEX)
    assert overview.status_code == 200
    assert overview.headers["Cache-Control"] == "no-store"
    assert overview.text.count("Draft Audit") == 2
    assert overview.text.count("Awaiting Audit") == 10

    for case_number, case_record in preview["cases"].items():
        path = f"{INDEX}/cases/{case_number}"
        assert f'href="{path}"' in overview.text
        response = client.get(path)
        assert response.status_code == 200
        for paragraph in case_record["narrative"].split("\n\n"):
            assert str(escape(paragraph)) in response.text
        assert case_record["question"] in response.text
        assert f'Decisions_Issued_in_{case_number[5:9]}/{case_number}.pdf' in response.text
        if case_number not in {FEBRUARY_CASE, DECEMBER_CASE}:
            assert "Awaiting Audit" in response.text
            assert "Proposed source-backed edits" not in response.text
            continue

        for rule_id in preview["rules"]:
            assert f'id="rule-{rule_id}"' in response.text
            assert f'href="{INDEX}/rules/{rule_id}"' in response.text
        for edit in case_record["review"]["edits"]:
            assert f'id="edit-{edit["id"]}"' in response.text
            for evidence_id in edit["evidence_ids"]:
                assert f'href="#evidence-{evidence_id}"' in response.text
                assert f'id="evidence-{evidence_id}"' in response.text
        assert ("Synthetic suggestions" in response.text) == (case_number == DECEMBER_CASE)

    for rule_id, rule in preview["rules"].items():
        response = client.get(f"{INDEX}/rules/{rule_id}")
        assert response.status_code == 200
        for case_number in (FEBRUARY_CASE, DECEMBER_CASE):
            assert f'href="{INDEX}/cases/{case_number}#rule-{rule_id}"' in response.text
        for citation in rule["citations"]:
            source = preview["sources"][citation["source_id"]]
            assert f'href="{source["url"]}"' in response.text


def test_preview_has_no_edit_routes(client, login):
    csrf_token = login("admin")
    assert client.get(f"{INDEX}/cases/missing").status_code == 404
    assert client.get(f"{INDEX}/rules/missing").status_code == 404
    response = client.post(f"{INDEX}/cases/{FEBRUARY_CASE}", data={"csrf_token": csrf_token})
    assert response.status_code == 405
    assert client.get("/admin/cases").status_code == 200
    assert client.get("/admin/rules").status_code == 200
