"""Payload contracts shared by the case editor and workstation model runner."""

from typing import Literal, TypedDict, cast

AnswerLabel = Literal["yes", "no"]
Confidence = Literal["low", "medium", "high"]
ANSWER_LABELS = ("yes", "no")
CONFIDENCE_LEVELS = ("low", "medium", "high")


class CaseContent(TypedDict):
    facts: str
    query: str
    label: AnswerLabel


class CaseJudgment(TypedDict):
    label: AnswerLabel | None
    ambiguous: bool
    abstained: bool
    confidence: Confidence | None


def _required_text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a single text string.")
    if not value.strip():
        raise ValueError(f"{field_name} is required.")
    if "\0" in value:
        raise ValueError(f"{field_name} contains an invalid character.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{field_name} contains an invalid character.") from None
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def validate_case_content(payload: object) -> CaseContent:
    if not isinstance(payload, dict) or payload.keys() != CaseContent.__required_keys__:
        raise ValueError("Expected exactly facts, query, and label.")
    label = payload["label"]
    if label not in ANSWER_LABELS:
        raise ValueError("Choose Yes or No as the reference answer.")
    return CaseContent(
        facts=_required_text(payload["facts"], "Narrative"),
        query=_required_text(payload["query"], "Question"),
        label=cast(AnswerLabel, label),
    )


def validate_case_judgment(payload: object) -> CaseJudgment:
    if not isinstance(payload, dict) or payload.keys() != CaseJudgment.__required_keys__:
        raise ValueError("Expected exactly label, ambiguous, abstained, and confidence.")
    if type(payload["ambiguous"]) is not bool or type(payload["abstained"]) is not bool:
        raise ValueError("The ambiguity and abstention fields must be booleans.")
    if payload["abstained"]:
        if payload["label"] is not None or payload["confidence"] is not None:
            raise ValueError("Abstention requires a null label and confidence.")
    elif payload["label"] not in ANSWER_LABELS or payload["confidence"] not in CONFIDENCE_LEVELS:
        raise ValueError("A judgment requires a Yes/No label and low, medium, or high confidence.")
    return cast(CaseJudgment, payload)
