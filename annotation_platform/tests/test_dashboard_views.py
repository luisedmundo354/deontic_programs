import pytest


@pytest.mark.parametrize("username", [None, "reviewer", "admin"])
def test_public_home_has_no_account_controls(client, login, username):
    if username:
        login(username)
    page = client.get("/")
    assert page.status_code == 200
    assert "USCIS Dashboard" in page.text
    assert 'href="/entaillab"' in page.text
    for private in ('href="/login"', 'href="/admin', 'href="/documents', "Sign out"):
        assert private not in page.text
    presentation = client.get("/entaillab")
    if username:
        assert "Open workspace" in presentation.text
        assert client.get("/login", follow_redirects=True).request.path == (
            "/admin/" if username == "admin" else "/documents"
        )
    else:
        assert 'href="/login"' in presentation.text
        assert client.get("/workspace").status_code == 302


def test_public_pages_leave_workspace_notifications_private(client, login):
    login("admin")
    with client.session_transaction() as session:
        session["_flashes"] = [("message", "Private test notification")]
    for path in ("/", "/entaillab"):
        assert "Private test notification" not in client.get(path).text
    assert "Private test notification" in client.get("/admin/").text


def test_explorer_statistics_pagination_and_text_search(client):
    first = client.get("/")
    assert first.text.count('class="case-link"') == 25
    assert "1–25 of 507" in first.text
    assert "501–507 of 507" in client.get("/?page=21").text
    assert "1–5 of 5" in client.get("/?reviewed=true&hard=true").text
    for query in ("uscis_aee8e304", "nov292018_01b5203", "labor+certification"):
        assert "No matching cases" not in client.get(f"/?q={query}").text
    assert "No matching cases" in client.get("/?q=NONEXISTENTTEXTTTTT").text
    assert client.get("/?outcome=Other").status_code == 400
    assert "1–25 of 79" in client.get("/?class=open_texture").text


def test_detail_pages_and_the_largest_authorities_record(client):
    case = client.get("/cases/uscis_aee8e304?reviewed=true")
    assert "Extracted facts" in case.text and "Original PDF" in case.text
    assert "authorities?reviewed=true" in case.text
    assert "annotations?reviewed=true" in case.text
    assert "Annotations" not in client.get("/cases/uscis_1dd2d053").text
    assert client.get("/cases/uscis_1dd2d053/annotations").status_code == 404
    assert client.get("/cases/not-a-case").status_code == 404
    page = client.get("/cases/uscis_0318994c/authorities")
    assert page.status_code == 200 and len(page.text) > 722259


def test_year_with_one_decision_has_clear_filter_and_singular_labels(client):
    page = client.get("/?year=2011")
    assert "1–1 of 1 case</span>" in page.text
    assert "Filtered by" in page.text
    assert 'aria-label="2011 · 1 case"' in page.text
