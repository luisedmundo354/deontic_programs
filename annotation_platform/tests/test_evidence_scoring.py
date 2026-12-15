import json
from pathlib import Path

import pytest

from lift_annotations.evidence_blocks import MIN_BLOCK_WORDS, evidence_blocks, word_count
from lift_annotations.evidence_scoring import score_selection
from lift_annotations.uscis_fact_review_import import INFERENCE_PACKAGE_PATH
from test_uscis_fact_reviews import _import_batch
from test_workspace import boot


def test_every_aao_block_preserves_original_text_and_minimum_word_count():
    cases = json.loads(INFERENCE_PACKAGE_PATH.read_text(encoding="utf-8"))["cases"]
    assert len(cases) == 30
    for case in cases:
        for field in ("source_text", "representation_text"):
            text = case[field]
            blocks = evidence_blocks(text)
            last_end = 0
            for block in blocks:
                assert last_end <= block.start < block.end <= len(text)
                assert not text[last_end:block.start].strip()
                assert word_count(text[block.start:block.end]) >= MIN_BLOCK_WORDS
                last_end = block.end
            assert not text[last_end:].strip()


def test_block_boundaries_keep_citations_and_the_short_remainder():
    ten_words = "The record includes a dated and signed letter from counsel."
    fifty_words = " ".join([ten_words] * 5)
    assert word_count(fifty_words) == 50
    assert word_count("8 C.F.R. § 204.5(k)(3)(ii)(A)") == 3
    citation = "See Example v. Agency, 153 F. Supp. 2d 7, 15 (D.D.C. 2001)."
    text = (fifty_words + " " + citation + " " + fifty_words +
            "\nThe filing was timely.")
    blocks = evidence_blocks(text)
    assert len(blocks) == 2
    assert text[blocks[0].start:blocks[0].end].endswith(citation)
    assert text[blocks[-1].start:blocks[-1].end].endswith("The filing was timely.")


@pytest.mark.parametrize("side", ["source", "representation"])
def test_scoring_keeps_the_source_first_and_pages_through_every_block(monkeypatch, side):
    scored_pairs = []
    candidate_text = " ".join(
        f"Exhibit {number} provides an address matching the address stated in the record." for number in range(24)
    )
    selected_text = "The address matches the record."

    class SinglePairModel:
        def score_batch(self, pairs, deadline):
            scored_pairs.append(pairs[0])
            return [{"support": .8, "contradiction": .1, "neutral": .1}]

    monkeypatch.setattr("lift_annotations.evidence_scoring.load_evidence_model", lambda _: SinglePairModel())
    cursor = 0
    received = []
    while cursor is not None:
        page = score_selection(Path("test-model"), side, selected_text, candidate_text, cursor)
        received.extend(candidate_text[row["start"]:row["end"]] for row in page["blocks"])
        cursor = page["next_cursor"]
    assert len(received) == len(evidence_blocks(candidate_text))
    expected = ([(selected_text, block) for block in received] if side == "source"
                else [(block, selected_text) for block in received])
    assert scored_pairs == expected


def test_evidence_endpoint_is_scoped_to_the_aao_batch_and_read_only(app, client, login, monkeypatch):
    assignment_id = json.loads(_import_batch(app, "--apply", package=INFERENCE_PACKAGE_PATH).output)[
        "first_assignment_id"
    ]
    url = f"/api/assignments/{assignment_id}/evidence-scores"
    headers = {"X-CSRFToken": login("admin")}
    page = client.get(f"/review/{assignment_id}")
    current_review = boot(page)["review"]
    assert "Find evidence" not in page.text
    assert client.post(url, json={}, headers=headers).status_code == 404
    app.config["EVIDENCE_MODEL_DIRECTORY"] = "test-model"
    data = boot(client.get(f"/review/{assignment_id}"))
    assert data["evidence_url"] == url
    request = dict(side="representation", start=0, end=30, content_hash=current_review["content_hash"], cursor=0)

    def score(directory, selected_side, selection, candidates, cursor):
        assert directory == Path("test-model") and selected_side == "representation" and cursor == 0
        assert selection == data["representation"][:30]
        assert candidates == data["source"]
        return dict(candidate_side="source", blocks=[], total=0, next_cursor=None)

    monkeypatch.setattr("lift_annotations.evidence_scoring.score_selection", score)
    assert client.post(url, json=request).status_code == 400
    assert client.post(url, json={**request, "end": 10**9}, headers=headers).status_code == 400
    assert client.post(url, json={**request, "content_hash": "old"}, headers=headers).status_code == 409
    result = client.post(url, json=request, headers=headers)
    assert result.status_code == 200 and result.json["candidate_side"] == "source"
    assert client.get(f"/api/assignments/{assignment_id}").json == current_review
    reviewer_token = login("reviewer")
    headers = {"X-CSRFToken": reviewer_token}
    assert client.post(url, json=request, headers=headers).status_code == 404
    ordinary_id = app.config["FIXTURE_IDS"]["assignments"]["reviewer"]
    assert client.post(f"/api/assignments/{ordinary_id}/evidence-scores", json=request, headers=headers).status_code == 404
