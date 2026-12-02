"""Normalize review requests and validate links within one review."""

from collections import defaultdict
from typing import Literal, TypedDict, cast
import uuid

from flask import abort

from .models import ReviewItem

SpanSide = Literal["source", "representation"]
SpanLabel = Literal["missing", "incorrect", "unsupported", "contradictory"]
ISSUE_LABELS: dict[SpanSide, tuple[SpanLabel, ...]] = {
    "source": ("missing", "incorrect", "contradictory"),
    "representation": ("unsupported", "contradictory"),
}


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
    if not isinstance(issues, list) or len(issues) > 100:
        abort(400, description="A review can contain at most 100 issues.")
    seen: set[str] = set()
    spans: list[ValidatedSpan] = []
    groups: dict[str, list[SpanSide]] = defaultdict(list)
    for issue in issues:
        if not isinstance(issue, dict):
            abort(400, description="An issue is invalid.")
        identifier = uuid_string(issue.get("id"))
        if identifier in seen:
            abort(400, description="Issue identifiers must be unique.")
        seen.add(identifier)

        raw_side, raw_label = issue.get("side"), issue.get("label")
        if not isinstance(raw_side, str) or raw_side not in ISSUE_LABELS:
            abort(400, description="Choose an issue type for the selected text.")
        side = cast(SpanSide, raw_side)
        if not isinstance(raw_label, str) or raw_label not in ISSUE_LABELS[side]:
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
            if label != "contradictory":
                abort(400, description="Only Contradictory highlights can have a counterpart.")
            groups[group].append(side)
        elif submit and label == "contradictory":
            abort(400, description="Link a counterpart for every contradiction before submitting.")
        spans.append(ValidatedSpan(
            id=identifier, side=side, start=start, end=end, quote=quote,
            label=label, comment=comment, link_group=group,
        ))
    if any(len(sides) != 2 or sides[0] == sides[1] for sides in groups.values()):
        abort(400, description="A contradiction link needs one highlight from each text.")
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
    if cannot_assess and rating is not None:
        abort(400, description="Choose a rating or cannot assess, not both.")
    if submit and ((cannot_assess and not comment.strip()) or (not cannot_assess and rating is None)):
        abort(400, description="Choose a rating, or explain why you cannot assess this representation.")
    issues = validate_spans(payload.get("issues", []), item, submit=submit)
    return ValidatedReview(
        revision=revision, rating=rating, cannot_assess=cannot_assess, comment=comment, issues=issues,
        submission_token=uuid_string(payload.get("submission_token")) if submit else None,
    )
