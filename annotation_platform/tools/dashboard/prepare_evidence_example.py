"""Score the two date claims in the public example using EntailLab's evidence model."""

import json
from pathlib import Path

from lift_annotations.evidence_checkpoint import MODEL_IDENTIFIER, MODEL_REVISION
from lift_annotations.evidence_scoring import score_selection

PLATFORM = Path(__file__).resolve().parents[2]
EXPORT = PLATFORM.parent / "data/uscis_received_fact_review/uscis_aao_annotations.json"
CASE_ID = "uscis_aee8e304"
CLAIMS = {
    "Certification deadline": "The labor certification was valid until March 7, 2017",
    "Mailing date": "USCIS records show that the particular Form I-140 referenced there was mailed on March 7, 2017",
}


def prepare_example() -> None:
    review = next(item for item in json.loads(EXPORT.read_text())["cases"] if item["case_id"] == CASE_ID)
    source = review["original_decision"]
    examples = []
    for name, claim in CLAIMS.items():
        highlight = next(span for span in review["extracted_facts"]["highlights"] if span["quoted_text"] == claim)
        relation = next(link for link in review["highlights_relations"]
                        if link["extracted_facts_highlight_id"] == highlight["highlight_id"])
        evidence = next(span for span in source["highlights"]
                        if span["highlight_id"] == relation["original_decision_highlight_id"])
        scores = []
        cursor = 0
        while cursor is not None:
            page = score_selection(PLATFORM / "instance/evidence_model", "representation", claim, source["text"], cursor)
            scores.extend(page["blocks"])
            cursor = page["next_cursor"]
        ranked = sorted(scores, key=lambda block: -block["scores"]["support"])
        examples.append(dict(
            name=name, claim=claim, relation_id=relation["relation_id"], label=highlight["label"],
            evidence=evidence["quoted_text"], total=len(ranked),
            candidates=[dict(text=source["text"][block["start"]:block["end"]], scores=block["scores"])
                        for block in ranked[:3]],
        ))
    data = dict(case_id=CASE_ID, model=MODEL_IDENTIFIER, revision=MODEL_REVISION, examples=examples)
    Path(__file__).with_name("evidence_example.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    prepare_example()
