"""Build ordered, complete-sentence blocks over canonical review text."""

from dataclasses import dataclass
from functools import lru_cache
import re

import pysbd

from .review_validation import SpanSide


MIN_BLOCK_WORDS = 51
SENTENCE_END = re.compile(r"""[.!?]["'’”\])}]*$""")
CITATION_OR_HEADING_END = re.compile(r"\b(?:Cong|Sess|Supp|Dec|No|Nos|Stat)\.$|(?:^|\n)\s*[IVX]+\.$")


@dataclass(frozen=True)
class EvidenceBlock:
    start: int
    end: int


def word_count(text: str) -> int:
    """Count whitespace-delimited words, including intact citations and amounts."""
    return sum(any(character.isalnum() for character in word) for word in text.split())


def opposite_side(selected_side: SpanSide) -> SpanSide:
    return "representation" if selected_side == "source" else "source"


@lru_cache(maxsize=60)
def evidence_blocks(text: str) -> tuple[EvidenceBlock, ...]:
    # Replace each layout character with a single space to retain code-point offsets.
    layout = re.sub(r"\s", " ", text)
    sentences = pysbd.Segmenter(language="en", clean=False, char_span=True).segment(layout)
    blocks = []
    start = len(text) - len(text.lstrip())
    end_of_text = len(text.rstrip())
    for sentence in sentences:
        end = len(text[:sentence.end].rstrip())
        # A parenthesized clause number or PDF heading may be a segment by itself.
        passage = text[start:end]
        if end != end_of_text and (not SENTENCE_END.search(passage) or CITATION_OR_HEADING_END.search(passage)):
            continue
        if word_count(passage) >= MIN_BLOCK_WORDS:
            blocks.append(EvidenceBlock(start, end))
            start = end + len(text[end:]) - len(text[end:].lstrip())

    if not blocks:
        raise ValueError("The opposite text is too short to create an evidence block.")
    if blocks[-1].end < end_of_text:
        blocks[-1] = EvidenceBlock(blocks[-1].start, end_of_text)
    return tuple(blocks)


def evidence_pair(selected_side: SpanSide, selected_text: str, candidate_text: str) -> tuple[str, str]:
    """Keep the original decision as the premise, whichever pane was selected."""
    if selected_side == "source":
        return selected_text, candidate_text
    return candidate_text, selected_text
