"""The two assessment formats served by the shared review workspace."""

from dataclasses import dataclass
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal, NotRequired, TypedDict


ReviewType = Literal["rule_representation", "uscis_fact_support"]
RULE_REPRESENTATION: ReviewType = "rule_representation"
USCIS_FACT_SUPPORT: ReviewType = "uscis_fact_support"


class CaseReviewContext(TypedDict):
    authorities_text: str
    encoded_rules_text: NotRequired[str]
    encoded_reasoning_text: NotRequired[str]
    decision_url: NotRequired[str]
    inference_question: NotRequired[str]


@cache
def _decision_layouts() -> dict[str, list[int]]:
    layout_path = Path(__file__).parent / "fixtures" / "uscis_inference_fact_review.layout.json"
    return json.loads(layout_path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class ReviewPresentation:
    item_name: str
    source_title: str
    representation_title: str
    note_only: bool = False
    use_decision_layout: bool = False

    @property
    def pane_titles(self) -> dict[str, str]:
        return {"source": self.source_title, "representation": self.representation_title}

    def source_paragraphs(self, source_text: str) -> list[str]:
        if not self.use_decision_layout:
            return []
        source_hash = sha256(source_text.encode("utf-8")).hexdigest()
        paragraph_starts = _decision_layouts().get(source_hash, [])
        paragraph_ends = paragraph_starts[1:] + [len(source_text)]
        return [source_text[start:end] for start, end in zip(paragraph_starts, paragraph_ends)]


PRESENTATIONS = {
    RULE_REPRESENTATION: ReviewPresentation("Rule", "Original rule", "Representation"),
    USCIS_FACT_SUPPORT: ReviewPresentation("Case", "Source case", "Extracted facts", note_only=True),
}

INFERENCE_FACTS_PRESENTATION = ReviewPresentation(
    "Case", "Original AAO decision", "Inference facts", note_only=True, use_decision_layout=True,
)


def review_presentation(review_type: ReviewType, context: CaseReviewContext | None) -> ReviewPresentation:
    if context and "decision_url" in context:
        return INFERENCE_FACTS_PRESENTATION
    return PRESENTATIONS[review_type]
