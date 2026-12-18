"""Prepare the published links and unpaired highlights for read-only navigation."""

from collections import Counter
from functools import cache

from ..review_presentation import INFERENCE_FACTS_PRESENTATION
from .dataset import published_reviews

SIDES = ("original_decision", "extracted_facts")
LABELS = {"supported": "Supported", "contradictory": "Contradictory", "missing": "Missing", "unsupported": "Unsupported"}


@cache
def review_findings() -> dict[str, int]:
    counts = Counter()
    for review in published_reviews().values():
        counts.update({span["label"] for side in SIDES for span in review[side]["highlights"]})
    return {label: counts[label] for label in LABELS}


def annotation_view(case_id: str) -> dict:
    review = published_reviews()[case_id]
    highlights = {span["highlight_id"]: span for side in SIDES for span in review[side]["highlights"]}
    entries = []
    for relation in review["highlights_relations"]:
        pair = {side: relation[f"{side}_highlight_id"] for side in SIDES}
        entries.append(dict(pair, identifier=relation["relation_id"], label=highlights[pair["extracted_facts"]]["label"]))
    for side in SIDES:
        for span in review[side]["highlights"]:
            if span["label"] in ("missing", "unsupported"):
                entries.append({side: span["highlight_id"], "label": span["label"], "identifier": span["highlight_id"]})
    entries.sort(key=lambda entry: (
        "extracted_facts" not in entry,
        highlights[entry.get("extracted_facts") or entry["original_decision"]]["start_offset"],
    ))
    source = review["original_decision"]["text"]
    return {
        "entries": entries,
        "counts": dict(Counter(entry["label"] for entry in entries)),
        "labels": LABELS,
        "notes": review["case_notes"],
        "panes": {
            "original_decision": {
                "paragraphs": INFERENCE_FACTS_PRESENTATION.source_paragraphs(source),
                "highlights": review["original_decision"]["highlights"],
            },
            "extracted_facts": {
                "paragraphs": [review["extracted_facts"]["text"]],
                "highlights": review["extracted_facts"]["highlights"],
            },
        },
    }
