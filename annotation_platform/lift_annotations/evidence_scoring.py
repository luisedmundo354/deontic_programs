"""Score a page of candidates without editing the current review."""

from pathlib import Path
from threading import Lock
from time import monotonic
from typing import TypedDict

from .evidence_blocks import evidence_blocks, evidence_pair, opposite_side
from .evidence_model import EvidenceScores, MAX_BATCH_SIZE, REQUEST_BUDGET_SECONDS, load_evidence_model
from .review_validation import SpanSide


_SCORING_SLOT = Lock()


class EvidenceBusyError(RuntimeError):
    pass


class ScoredBlock(TypedDict):
    start: int
    end: int
    scores: EvidenceScores


class EvidencePage(TypedDict):
    candidate_side: SpanSide
    blocks: list[ScoredBlock]
    total: int
    next_cursor: int | None


def score_selection(
    model_directory: Path, selected_side: SpanSide, selected_text: str, candidate_text: str, cursor: int,
) -> EvidencePage:
    deadline = monotonic() + REQUEST_BUDGET_SECONDS
    if not _SCORING_SLOT.acquire(blocking=False):
        raise EvidenceBusyError("Evidence scoring is busy. Please try again.")
    try:
        candidates = evidence_blocks(candidate_text)
        if not 0 <= cursor < len(candidates):
            raise ValueError("The evidence results position is invalid.")
        page = candidates[cursor:cursor + MAX_BATCH_SIZE]
        pairs = [evidence_pair(selected_side, selected_text, candidate_text[block.start:block.end])
                 for block in page]
        scores = load_evidence_model(model_directory).score_batch(pairs, deadline)
    finally:
        _SCORING_SLOT.release()
    next_cursor = cursor + len(scores)
    return EvidencePage(
        candidate_side=opposite_side(selected_side),
        blocks=[ScoredBlock(start=block.start, end=block.end, scores=block_scores)
                for block, block_scores in zip(page[:len(scores)], scores, strict=True)],
        total=len(candidates),
        next_cursor=next_cursor if next_cursor < len(candidates) else None,
    )
