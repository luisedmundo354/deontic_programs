import json
import re
from html import unescape
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lift_annotations.models import Assignment, Document, ReviewItem
from lift_annotations.preparation.package import package_hash
from lift_annotations.uscis_fact_review_import import INFERENCE_PACKAGE_PATH, PACKAGE_PATH
from test_workspace import boot


def _import_batch(app, *arguments, package=PACKAGE_PATH):
    return app.test_cli_runner().invoke(args=[
        "import-uscis-fact-review", "--reviewer", "admin", "--package", str(package), *arguments,
    ])


def test_preview_apply_and_replay_keep_one_private_batch(app):
    preview = _import_batch(app)
    assert preview.exit_code == 0, preview.output
    assert json.loads(preview.output)["assignments_to_create"] == 30
    with Session(app.extensions["annotation_engine"]) as session:
        assert session.scalar(select(func.count()).select_from(Document)) == 1

    applied = _import_batch(app, "--apply")
    assert applied.exit_code == 0, applied.output
    result = json.loads(applied.output)
    replay = _import_batch(app, "--apply")
    assert replay.exit_code == 0, replay.output
    assert json.loads(replay.output) == {**result, "status": "already_imported"}
    with Session(app.extensions["annotation_engine"]) as session:
        document = session.get(Document, result["document_id"])
        assert document.review_type == "uscis_fact_support"
        assert session.scalar(select(func.count()).select_from(ReviewItem).where(
            ReviewItem.document_id == document.id,
        )) == 30
        assert session.scalar(select(func.count()).select_from(Assignment).join(ReviewItem).where(
            ReviewItem.document_id == document.id,
        )) == 30


def test_case_workspace_notes_highlight_and_queue_round_trip(app, client, login, payload):
    result = json.loads(_import_batch(app, "--apply").output)
    first_assignment = result["first_assignment_id"]
    url = f"/review/{first_assignment}"
    login("reviewer")
    assert client.get(url).status_code == 404
    assert "Received case fact review" not in client.get("/documents").text

    token = login("admin")
    page = client.get(url)
    data = boot(page)
    assert data["pane_titles"] == {"source": "Source case", "representation": "Extracted facts"}
    assert data["note_only"] is True and data["total_count"] == 30
    assert data["select_before_label"] is False
    assert "Supplied authorities" in page.text and "Program reasoning" in page.text
    assert 'id="overall-comment"' in page.text and 'name="rating"' not in page.text
    assert "historical_disposition" not in page.text and "judgment_class" not in page.text
    assert boot(client.get(data["next_url"]))["previous_url"] == url

    saved_payload = {**payload, "content_hash": data["review"]["content_hash"], "submission_token": str(uuid4())}
    headers = {"X-CSRFToken": token}
    draft_url = f"/api/assignments/{first_assignment}/draft"
    submit_url = f"/api/assignments/{first_assignment}/submit"
    assert client.post(submit_url, json=saved_payload, headers=headers).status_code == 400
    assert client.put(draft_url, json=saved_payload, headers=headers).status_code == 200
    assert client.post(submit_url, json={**saved_payload, "revision": 1, "rating": 5}, headers=headers).status_code == 400

    note = "The evidence leaves a requirement unresolved. I would need more information to decide."
    span = {
        "id": str(uuid4()), "side": "representation", "start": 0, "end": 10,
        "quote": data["representation"][:10], "label": "unsupported", "comment": "Review this claim.", "link_group": None,
    }
    response = client.post(submit_url, json={**saved_payload, "revision": 1, "comment": note, "issues": [span]}, headers=headers)
    assert response.status_code == 200
    saved = response.get_json()
    assert saved["submitted"] and saved["rating"] is None
    assert saved["comment"] == note and saved["issues"] == [span]
    assert boot(client.get(url))["review"]["comment"] == note
    assert json.loads(_import_batch(app, "--apply").output)["status"] == "already_imported"
    assert boot(client.get(url))["review"]["issues"] == [span]

    inspection = client.get(f"/admin/reviews/{first_assignment}").text
    assert "Extracted facts" in inspection and note in inspection
    assert "No rating saved yet" not in inspection
    export = client.get("/admin/exports/json").get_json()
    assert any(review["assignment_id"] == first_assignment and review["comment"] == note for review in export["reviews"])


def test_import_rejects_changed_case_content_and_non_admin_accounts(app, tmp_path):
    result = app.test_cli_runner().invoke(args=["import-uscis-fact-review", "--reviewer", "reviewer", "--apply"])
    assert result.exit_code != 0 and "active administrator" in result.output
    assert _import_batch(app, "--apply").exit_code == 0

    package = json.loads(PACKAGE_PATH.read_text(encoding="utf-8"))
    case = package["cases"][0]
    case["source_text"] += " Additional claim."
    case["content_hash"] = package_hash(case)
    package["content_hash"] = package_hash(package)
    conflicts = tmp_path / "conflicting-uscis-review.json"
    conflicts.write_text(json.dumps(package), encoding="utf-8")
    result = _import_batch(app, "--apply", package=conflicts)
    assert result.exit_code != 0 and "Existing review content conflicts with" in result.output


def test_inference_batch_displays_exact_inputs_and_preserves_prior_review(app, client, login, payload):
    original = json.loads(_import_batch(app, "--apply").output)
    original_assignment = original["first_assignment_id"]
    original_url = f"/review/{original_assignment}"
    token = login("admin")
    data = boot(client.get(original_url))
    note = "Keep this saved annotation tied to its original pair."
    saved = client.put(f"/api/assignments/{original_assignment}/draft", headers={"X-CSRFToken": token},
                       json={**payload, "content_hash": data["review"]["content_hash"], "comment": note})
    assert saved.status_code == 200

    preview = _import_batch(app, package=INFERENCE_PACKAGE_PATH)
    assert preview.exit_code == 0 and json.loads(preview.output)["assignments_to_withdraw"] == 30
    imported = _import_batch(app, "--apply", package=INFERENCE_PACKAGE_PATH)
    assert imported.exit_code == 0, imported.output
    corrected = json.loads(imported.output)
    assert corrected["assignments"] == corrected["withdrawn_previous_assignments"] == 30
    page = client.get(f"/review/{corrected['first_assignment_id']}")
    row = json.loads(INFERENCE_PACKAGE_PATH.read_text(encoding="utf-8"))["cases"][0]
    data = boot(page)
    assert data["source"] == row["source_text"] and "ORDER:" in data["source"]
    assert data["representation"] == row["representation_text"]
    paragraphs = re.findall(r'<p class="decision-paragraph">(.*?)</p>', page.text, re.S)
    assert len(paragraphs) > 20
    assert "".join(map(unescape, paragraphs)) == data["source"]
    assert any(paragraph.startswith("The Director of the Texas Service Center denied") for paragraph in paragraphs)
    assert data["pane_titles"] == {"source": "Original AAO decision", "representation": "Inference facts"}
    assert data["select_before_label"] is True
    assert len(re.findall(r'data-label="[^"]+"\s+disabled>', page.text)) == 7
    row_template = page.text.split('id="highlight-row-template"', 1)[1].split('</template>', 1)[0]
    assert 'data-remove-highlight' in row_template
    assert page.text.count('<div class="text-scroll">') == 2
    assert "Rules supplied at inference" in page.text and "Question supplied at inference" in page.text
    assert row["review_context"]["decision_url"] in page.text
    assert "Program reasoning" not in page.text
    assert client.get(original_url).status_code == 404
    assert note in client.get(f"/admin/reviews/{original_assignment}").text
    assert json.loads(_import_batch(app, "--apply", package=INFERENCE_PACKAGE_PATH).output)["status"] == "already_imported"


def test_supported_pair_survives_save_submission_inspection_and_export(app, client, login, payload):
    result = _import_batch(app, "--apply", package=INFERENCE_PACKAGE_PATH)
    assert result.exit_code == 0, result.output
    assignment_id = json.loads(result.output)["first_assignment_id"]
    token = login("admin")
    page = client.get(f"/review/{assignment_id}")
    data = boot(page)
    assert page.text.count('data-label="supported"') == 2
    draft_url = f"/api/assignments/{assignment_id}/draft"
    submit_url = f"/api/assignments/{assignment_id}/submit"
    headers = {"X-CSRFToken": token}
    group = str(uuid4())
    spans = [
        dict(id=str(uuid4()), side=side, start=0, end=44, quote=data[side][:44],
             label="supported", link_group=None, comment="")
        for side in ("source", "representation")
    ]
    payload.update(content_hash=data["review"]["content_hash"], comment="The source supports this claim.",
                   submission_token=str(uuid4()), issues=[spans[0]])
    saved = client.put(draft_url, json=payload, headers=headers)
    assert saved.status_code == 200, saved.json
    payload["revision"] = saved.json["revision"]
    unpaired = client.post(submit_url, json=payload, headers=headers)
    assert unpaired.status_code == 400 and "supported claim" in unpaired.json["message"]

    for span in spans:
        span["link_group"] = group
    payload["issues"] = [spans[0], {**spans[1], "label": "contradictory"}]
    mixed = client.put(draft_url, json=payload, headers=headers)
    assert mixed.status_code == 400 and "same label" in mixed.json["message"]
    payload["issues"] = spans
    submitted = client.post(submit_url, json=payload, headers=headers)
    assert submitted.status_code == 200 and submitted.json["submitted"], submitted.json
    loaded = client.get(f"/api/assignments/{assignment_id}").json
    assert sorted(loaded["issues"], key=lambda issue: issue["side"]) == sorted(spans, key=lambda issue: issue["side"])
    inspection = client.get(f"/admin/reviews/{assignment_id}").text
    assert "Supported" in inspection and "Counterpart in Original AAO decision" in inspection
    exported = client.get("/admin/exports/json").json
    record = next(row for row in exported["reviews"] if row["assignment_id"] == assignment_id)
    assert sum(span["link_group"] == group for span in record["issues"]) == 2
