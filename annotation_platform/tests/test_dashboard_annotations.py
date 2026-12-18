from collections import Counter

from lift_annotations.dashboard.annotations import SIDES, annotation_view, review_findings
from lift_annotations.dashboard.dataset import published_reviews


def test_all_reviewed_texts_and_relationships_are_exact():
    counts = Counter()
    total = 0
    for identifier, review in published_reviews().items():
        view = annotation_view(identifier)
        counts.update(view["counts"])
        assert view["notes"] == review["case_notes"]
        for side in SIDES:
            assert "".join(view["panes"][side]["paragraphs"]) == review[side]["text"]
            highlights = {span["highlight_id"]: span for span in review[side]["highlights"]}
            total += len(highlights)
            assert {entry[side] for entry in view["entries"] if side in entry} == set(highlights)
        relations = {row["relation_id"]: row for row in review["highlights_relations"]}
        for entry in view["entries"]:
            if entry["identifier"] in relations:
                for side in SIDES:
                    assert entry[side] == relations[entry["identifier"]][f"{side}_highlight_id"]
    assert total == 566
    assert counts == {"supported": 208, "contradictory": 5, "missing": 96, "unsupported": 44}
    assert review_findings() == {"supported": 30, "contradictory": 4, "missing": 27, "unsupported": 17}


def test_annotations_are_read_only(client):
    page = client.get("/cases/uscis_aee8e304/annotations")
    assert "Original AAO decision" in page.text
    assert "Case assessment" in page.text
    assert "annotation.js" not in page.text and "assignment_id" not in page.text
    assert "textarea" not in page.text and "<form" not in page.text
    assert client.post("/cases/uscis_aee8e304/annotations").status_code == 405


def test_precomputed_suggestions_are_real_source_passages_and_review_links():
    from lift_annotations.dashboard.dataset import evidence_example
    from lift_annotations.evidence_checkpoint import MODEL_IDENTIFIER, MODEL_REVISION

    demo = evidence_example()
    assert (demo["model"], demo["revision"]) == (MODEL_IDENTIFIER, MODEL_REVISION)
    review = published_reviews()[demo["case_id"]]
    for example in demo["examples"]:
        relation = next(link for link in review["highlights_relations"] if link["relation_id"] == example["relation_id"])
        for side, field in (("original_decision", "evidence"), ("extracted_facts", "claim")):
            span = next(item for item in review[side]["highlights"] if item["highlight_id"] == relation[side+"_highlight_id"])
            assert example[field] == span["quoted_text"]
            assert example["label"] == span["label"]
        assert len(example["candidates"]) == 3 and example["total"] == 23
        previous_score = 1
        for candidate in example["candidates"]:
            assert candidate["text"] in review["original_decision"]["text"]
            assert abs(sum(candidate["scores"].values()) - 1) < 1e-5
            assert candidate["scores"]["support"] <= previous_score
            previous_score = candidate["scores"]["support"]
