"""Compact inclusion rows keep their form targets and document order."""
import re
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from lift_annotations.models import Document, ReviewItem


def test_table_rows_submit_only_their_own_decision(app, client, login):
    original_id = app.config["FIXTURE_IDS"]["item"]
    with Session(app.extensions["annotation_engine"]) as session:
        original = session.get(ReviewItem, original_id)
        other = ReviewItem(document_id=original.document_id, title="Later item", position=90,
                           source_text="Literal <script>alert('source')</script>",
                           representation_text="Another meaning.", content_hash="b" * 64)
        session.add(other); session.flush(); other_id = other.id
        session.commit()
    token = login("admin")
    page = client.get("/admin/items").text
    assert 'class="table admin-table admin-inclusion-table"' in page
    assert '<div class="admin-card-list">' not in page
    assert "<script>alert('source')</script>" not in page
    for item_id in (original_id, other_id):
        row = re.search(r'<tr data-item-id="' + item_id + r'">(.*?)</tr>', page, re.S).group(1)
        assert row.count(f'form="inclusion-{item_id}"') == 2
        assert f'id="inclusion-{item_id}"' in row and f'/admin/items/{item_id}/disposition' in row
        assert 'rows="1"' in row and "Save decision" in row
    endpoint = f"/admin/items/{other_id}/disposition"
    assert client.post(endpoint, data={"disposition": "excluded", "reason": "Not this batch"}).status_code == 400
    assert client.post(endpoint, data={"csrf_token": token, "disposition": "excluded",
                                       "reason": "Not this batch\nNeeds another study"}).status_code == 302
    with Session(app.extensions["annotation_engine"]) as session:
        assert session.get(ReviewItem, original_id).disposition == "included"
        other = session.get(ReviewItem, other_id)
        assert other.disposition == "excluded" and other.disposition_reason == "Not this batch\nNeeds another study"
    filtered = client.get("/admin/items?disposition=excluded").text
    assert "<strong>Rule 2</strong>" in filtered and "<strong>Rule 1</strong>" not in filtered
    response = client.post(endpoint + "?disposition=excluded", data={
        "csrf_token": token, "disposition": "included", "reason": "",
    })
    assert response.status_code == 302
    assert parse_qs(urlparse(response.location).query)["disposition"] == ["excluded"]


def test_table_uses_document_position_before_document_id(app, client, login):
    with Session(app.extensions["annotation_engine"]) as session:
        document = Document(id="00000000-0000-4000-8000-000000000001", title="Second document", position=30)
        session.add(document); session.flush()
        session.add(ReviewItem(document_id=document.id, title="Later document rule", position=0,
                               source_text="Later source.", representation_text="Later meaning.", content_hash="b" * 64))
        session.commit()
    login("admin")
    page = client.get("/admin/items").text
    assert page.index('scope="rowgroup">Test document') < page.index('scope="rowgroup">Second document')
    bodies = re.findall(r"<tbody>(.*?)</tbody>", page, re.S)
    assert len(bodies) == 2 and all(body.count('scope="rowgroup"') == 1 for body in bodies)
