"""Reference evidence reviewed for the verified LIFT benchmark cases."""

import hashlib
import json

from sqlalchemy import CheckConstraint, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base


def verified_case_content_hash(content: dict) -> str:
    return _canonical_json_sha256(content)


def verified_representations_sha256(representations: list[dict]) -> str:
    return _canonical_json_sha256(representations)


def verified_verbalizations_sha256(verbalizations: list[dict]) -> str:
    return _canonical_json_sha256(verbalizations)


def _canonical_json_sha256(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class VerifiedCaseReference(Base):
    __tablename__ = "verified_case_references"

    case_id: Mapped[str] = mapped_column(ForeignKey("factual_cases.id"), primary_key=True)
    parent_case_id: Mapped[str | None] = mapped_column(ForeignKey("factual_cases.id"), index=True)
    corpus_sha256: Mapped[str] = mapped_column(String(64))
    case_content_sha256: Mapped[str] = mapped_column(String(64))
    representations: Mapped[list[dict]] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint("parent_case_id IS NULL OR parent_case_id <> case_id", name="verified_case_distinct_parent"),
    )


class VerifiedRuleModule(Base):
    __tablename__ = "verified_rule_modules"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16))
    program_text: Mapped[str] = mapped_column(Text)
    verbalizations: Mapped[list[dict]] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint("language IN ('scasp','l4')", name="verified_rule_module_language"),
    )


class VerifiedCoverageSource(Base):
    __tablename__ = "verified_coverage_sources"

    check_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    check_label: Mapped[str] = mapped_column(Text)
    citation: Mapped[str] = mapped_column(Text)
    source_rule_id: Mapped[str | None] = mapped_column(ForeignKey("preparation_rules.id"), index=True)
    source_rule_text_sha256: Mapped[str | None] = mapped_column(String(64))
    source_unavailable: Mapped[bool]
    module_ids: Mapped[list[str]] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint("position >= 0", name="verified_coverage_position"),
        CheckConstraint(
            "(source_unavailable AND source_rule_id IS NULL AND source_rule_text_sha256 IS NULL) OR "
            "(NOT source_unavailable AND source_rule_id IS NOT NULL AND source_rule_text_sha256 IS NOT NULL)",
            name="verified_coverage_source_state",
        ),
    )
