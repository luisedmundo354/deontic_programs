"""Per-unit editing retains exact content, read-only output, and list navigation."""
from html.parser import HTMLParser
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy.orm import Session

from lift_annotations.preparation.exports import preparation_snapshot
from lift_annotations.preparation.models import PreparationUnit, UnitCodeDraft
from lift_annotations.preparation.package import digest


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        if tag == "a":
            self.links.append(dict(attributes))


def boot(response):
    return json.loads(re.search(
        r'<script id="unit-code-data" type="application/json">(.*?)</script>', response.text, re.S,
    ).group(1))


def snapshot(engine):
    result = preparation_snapshot(engine)
    result.pop("exported_at")
    return result


def test_code_view_requires_admin_and_existing_unit(client, login, prepared):
    path = f"/admin/units/{prepared['unit']}/code"
    assert client.get(path).status_code == 302
    login("reviewer")
    assert client.get(path).status_code == 403
    login("admin")
    assert client.get(path).status_code == 200
    assert client.get("/admin/units/nonexistent/code").status_code == 404


def test_empty_unit_code_is_separate_from_original_references(client, login, prepared, source_package):
    login("admin")
    response = client.get(f"/admin/units/{prepared['unit']}/code")
    data = boot(response)
    texts = data["texts"]
    for language in ("l4", "scasp"):
        assert data["drafts"][language]["code_text"] == ""
        assert data["drafts"][language]["verbalization"]["text"] is None
        assert data["save_urls"][language].endswith(f"/code/{language}")
    assert texts["unit-source-excerpt"] == source_package["rules"][0]["text"]
    assert "No saved s(CASP) unit code." in response.text
    assert "No saved L4 verbalization." in response.text
    references = [value for key, value in texts.items() if key.startswith("reference-")]
    assert references == [source_package["encodings"][0]["program_text"]]
    assert "Original code references (read-only)" in response.text
    active = [link for link in Links(response.text).links if link.get("aria-current") == "page"]
    assert [link["href"] for link in active] == ["/admin/units"]


@pytest.mark.parametrize("unit_revision", [0, 1])
def test_exact_saved_content_status_and_no_writes(app, client, login, prepared, unit_revision):
    code = '\n😀 & <script>alert("code")</script>\r\nDECLARE flight'
    verbalization = '\nFlight 🛩️ is allowed.\r\n</script><script>alert("text")</script>'
    engine = app.extensions["annotation_engine"]
    with Session(engine) as session:
        session.get(PreparationUnit, prepared["unit"]).revision = unit_revision
        for language in ("l4", "scasp"):
            session.add(UnitCodeDraft(
                unit_id=prepared["unit"], language=language, code_text=code,
                code_hash=digest(code), revision=2, source_unit_revision=0,
                verbalization_text=verbalization, verbalization_code_hash=digest(code),
                verbalization_unit_revision=0, generator_version="stored-test-output",
            ))
        session.commit()
    before = snapshot(engine)
    token = login("admin")
    path = f"/admin/units/{prepared['unit']}/code"
    response = client.get(path)
    data = boot(response)
    for language in ("l4", "scasp"):
        assert data["drafts"][language]["code_text"] == code
        assert data["drafts"][language]["verbalization"]["text"] == verbalization
    assert '<script>alert("code")' not in response.text
    assert '<script>alert("text")' not in response.text
    assert "&lt;script&gt;" in response.text
    assert response.text.count('data-code-input') == 2
    assert response.text.count('rows="12" readonly') == 2
    assert response.text.count('type="submit"') == 3  # Sign out and two independent saves.
    assert response.text.count('type="button" disabled aria-label="Verbalize ') == 2
    assert 'Save L4' in response.text and 'Save s(CASP)' in response.text
    # JavaScript enables active editors only after restoring text and handlers.
    assert response.text.count('maxlength="200000" disabled') == 2
    assert response.text.count('type="submit" disabled') == 2
    if unit_revision:
        assert 'data-code-alignment class="subtle">needs review<' in response.text
        assert 'data-generation-status class="subtle">stale<' in response.text
        assert "The source boundaries changed" in response.text
    else:
        assert response.text.count(">current<") == 4
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert client.open(path, method=method, headers={"X-CSRFToken": token}).status_code == 405
    assert snapshot(engine) == before


def test_inactive_unit_disables_editing_and_saving(app, client, login, prepared):
    with Session(app.extensions["annotation_engine"]) as session:
        unit = session.get(PreparationUnit, prepared["unit"])
        unit.active, unit.start, unit.end = False, None, None
        session.commit()
    login("admin")
    response = client.get(f"/admin/units/{prepared['unit']}/code")
    assert not boot(response)["active"]
    assert 'This unit is disabled.' in response.text
    assert response.text.count('maxlength="200000" disabled') == 2
    assert response.text.count('type="submit" disabled') == 2


def test_units_code_link_and_back_link_preserve_list_navigation(client, login, prepared):
    login("admin")
    query = {"q": "Flight", "source": "darpa_lift_rules", "disposition": "all"}
    listing = client.get("/admin/units", query_string=query)
    links = Links(listing.text).links
    code_link = next(link["href"] for link in links if f"/units/{prepared['unit']}/code" in link["href"])
    assert any(f"/rules/{prepared['rule']}/units" in link["href"] for link in links)
    assert "View rule" not in listing.text and "Open code" in listing.text
    view = client.get(code_link)
    back = next(link["href"] for link in Links(view.text).links
                if urlsplit(link["href"]).path == "/admin/units" and urlsplit(link["href"]).query)
    assert parse_qs(urlsplit(back).query) == {key: [value] for key, value in (query | {"page": "1"}).items()}
