"""Normalize review requests and validate links within one review."""

from collections import defaultdict
from typing import Literal, TypedDict, cast
import uuid

from flask import abort

from .models import ReviewItem

SpanSide = Literal["source", "representation"]
SpanLabel = Literal["missing", "incorrect", "unsupported", "contradictory", "supported"]
ISSUE_LABELS: dict[SpanSide, tuple[SpanLabel, ...]] = {
    "source": ("missing", "incorrect", "contradictory"),
    "representation": ("unsupported", "contradictory"),
}
AAO_ISSUE_LABELS: dict[SpanSide, tuple[SpanLabel, ...]] = {
    side: labels + ("supported",) for side, labels in ISSUE_LABELS.items()
}
LINKED_LABELS = frozenset(("contradictory", "supported"))


def issue_labels_for(item: ReviewItem) -> dict[SpanSide, tuple[SpanLabel, ...]]:
    return AAO_ISSUE_LABELS if item.is_aao_inference_review else ISSUE_LABELS


class ValidatedSpan(TypedDict):
    id: str
    side: SpanSide
    start: int
    end: int
    quote: str
    label: SpanLabel
    comment: str
    link_group: str | None


class ValidatedReview(TypedDict):
    revision: int
    rating: int | None
    cannot_assess: bool
    comment: str
    issues: list[ValidatedSpan]
    submission_token: str | None


def uuid_string(value: object) -> str:
    if isinstance(value, str):
        try:
            if str(uuid.UUID(value)) == value:
                return value
        except ValueError:
            pass
    abort(400, description="An annotation identifier is invalid.")


def bounded_string(value: object, limit: int, description: str) -> str:
    if not isinstance(value, str) or len(value) > limit:
        abort(400, description=description)
    return value


def validate_spans(issues: object, item: ReviewItem, *, submit: bool) -> list[ValidatedSpan]:
    maximum_highlights = 300 if item.is_aao_inference_review else 100
    if not isinstance(issues, list) or len(issues) > maximum_highlights:
        abort(400, description=f"A review can contain at most {maximum_highlights} highlights.")
    seen: set[str] = set()
    spans: list[ValidatedSpan] = []
    issue_labels = issue_labels_for(item)
    groups: dict[str, list[tuple[SpanSide, SpanLabel]]] = defaultdict(list)
    for issue in issues:
        if not isinstance(issue, dict):
            abort(400, description="An issue is invalid.")
        identifier = uuid_string(issue.get("id"))
        if identifier in seen:
            abort(400, description="Issue identifiers must be unique.")
        seen.add(identifier)

        raw_side, raw_label = issue.get("side"), issue.get("label")
        if not isinstance(raw_side, str) or raw_side not in issue_labels:
            abort(400, description="Choose an issue type for the selected text.")
        side = cast(SpanSide, raw_side)
        if not isinstance(raw_label, str) or raw_label not in issue_labels[side]:
            abort(400, description="Choose an issue type for the selected text.")
        label = cast(SpanLabel, raw_label)
        text = item.source_text if side == "source" else item.representation_text
        start, end = issue.get("start"), issue.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
            abort(400, description="A highlighted range is invalid.")
        quote = text[start:end]
        if issue.get("quote") != quote:
            abort(400, description="A highlight no longer matches the selected text.")
        comment = bounded_string(issue.get("comment", ""), 2000, "Issue comments must be at most 2,000 characters.")

        group = issue.get("link_group")
        if group is not None:
            group = uuid_string(group)
            if label not in LINKED_LABELS:
                allowed_labels = "Contradictory or Supported" if item.is_aao_inference_review else "Contradictory"
                abort(400, description=f"Only {allowed_labels} highlights can have a counterpart.")
            groups[group].append((side, label))
        elif submit and label in LINKED_LABELS:
            required_pair = "contradiction" if label == "contradictory" else "supported claim"
            abort(400, description=f"Link a counterpart for every {required_pair} before submitting.")
        spans.append(ValidatedSpan(
            id=identifier, side=side, start=start, end=end, quote=quote,
            label=label, comment=comment, link_group=group,
        ))
    for members in groups.values():
        if len(members) != 2 or members[0][0] == members[1][0]:
            abort(400, description="A link needs one highlight from each text.")
        if members[0][1] != members[1][1]:
            abort(400, description="Linked highlights must have the same label.")
    return spans


def validate_payload(payload: object, item: ReviewItem, *, submit: bool) -> ValidatedReview:
    if not isinstance(payload, dict):
        abort(400, description="Expected an annotation object.")
    revision = payload.get("revision")
    if type(revision) is not int or revision < 0:
        abort(400, description="The saved revision is invalid.")
    if payload.get("content_hash") != item.content_hash:
        abort(409, description="This item's text changed. Keep a copy of your work and reload.")
    rating = payload.get("rating")
    if rating is not None and (type(rating) is not int or not 1 <= rating <= 5):
        abort(400, description="Choose a quality rating from 1 to 5.")
    cannot_assess = payload.get("cannot_assess", False)
    if type(cannot_assess) is not bool:
        abort(400, description="The assessment option is invalid.")
    comment = bounded_string(payload.get("comment", ""), 5000, "Comments must be at most 5,000 characters.")
    if item.document.presentation.note_only:
        if rating is not None or cannot_assess:
            abort(400, description="Use the case assessment note for this review.")
        if submit and not comment.strip():
            abort(400, description="Add a case assessment before submitting.")
    else:
        if cannot_assess and rating is not None:
            abort(400, description="Choose a rating or cannot assess, not both.")
        if submit and ((cannot_assess and not comment.strip()) or (not cannot_assess and rating is None)):
            abort(400, description="Choose a rating, or explain why you cannot assess this representation.")
    issues = validate_spans(payload.get("issues", []), item, submit=submit)
    return ValidatedReview(
        revision=revision, rating=rating, cannot_assess=cannot_assess, comment=comment, issues=issues,
        submission_token=uuid_string(payload.get("submission_token")) if submit else None,
    )
