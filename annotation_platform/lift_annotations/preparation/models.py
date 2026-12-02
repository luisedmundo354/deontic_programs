"""Immutable imported evidence and mutable, versioned preparation drafts."""
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..models import Base, now


class PreparationDataset(Base):
    __tablename__ = "preparation_datasets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    key: Mapped[str] = mapped_column(String(100), unique=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    sources: Mapped[list] = mapped_column(JSON)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PreparationRule(Base):
    __tablename__ = "preparation_rules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("preparation_datasets.id"), index=True)
    external_key: Mapped[str] = mapped_column(Text)
    source_key: Mapped[str] = mapped_column(Text, index=True)
    source: Mapped[dict] = mapped_column(JSON)
    section_key: Mapped[str] = mapped_column(Text)
    heading: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    disposition: Mapped[str] = mapped_column(String(16), default="included")
    disposition_reason: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=0)
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("preparation_rules.id", name="preparation_rule_successor"), index=True,
    )
    combination: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    dataset: Mapped[PreparationDataset] = relationship()
    units: Mapped[list["PreparationUnit"]] = relationship(order_by="PreparationUnit.slot")
    references: Mapped[list["RuleEncodingLink"]] = relationship()
    __table_args__ = (
        UniqueConstraint("dataset_id", "external_key", name="preparation_rule_identity"),
        CheckConstraint("revision >= 0", name="preparation_rule_revision"),
        CheckConstraint("superseded_by_id IS NULL OR superseded_by_id <> id", name="preparation_rule_not_self_superseded"),
        CheckConstraint("disposition IN ('included','excluded')", name="preparation_rule_disposition"),
        CheckConstraint("disposition='included' OR length(trim(disposition_reason))>0", name="preparation_rule_reason"),
    )


class EncodingReference(Base):
    __tablename__ = "encoding_references"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("preparation_datasets.id"), index=True)
    external_key: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16))
    module: Mapped[str] = mapped_column(Text)
    program_text: Mapped[str] = mapped_column(Text)
    program_hash: Mapped[str] = mapped_column(String(64))
    provenance: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("dataset_id", "external_key", name="encoding_reference_identity"),
        CheckConstraint("language IN ('l4','scasp')", name="encoding_reference_language"),
    )


class RuleEncodingLink(Base):
    __tablename__ = "rule_encoding_links"
    rule_id: Mapped[str] = mapped_column(ForeignKey("preparation_rules.id"), primary_key=True)
    reference_id: Mapped[str] = mapped_column(ForeignKey("encoding_references.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))
    source_spans: Mapped[list] = mapped_column(JSON)
    reference: Mapped[EncodingReference] = relationship()
    __table_args__ = (CheckConstraint("role IN ('substantive','support')", name="rule_encoding_role"),)


class PreparationUnit(Base):
    __tablename__ = "preparation_units"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rule_id: Mapped[str] = mapped_column(ForeignKey("preparation_rules.id"), index=True)
    slot: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean)
    start: Mapped[int | None] = mapped_column(Integer)
    end: Mapped[int | None] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    rule: Mapped[PreparationRule] = relationship(back_populates="units")
    drafts: Mapped[list["UnitCodeDraft"]] = relationship(order_by="UnitCodeDraft.language")
    __table_args__ = (
        UniqueConstraint("rule_id", "slot", name="preparation_unit_slot"),
        CheckConstraint("slot BETWEEN 1 AND 5", name="preparation_unit_slot_bounds"),
        CheckConstraint("revision >= 0", name="preparation_unit_revision"),
        CheckConstraint('(active AND start IS NOT NULL AND "end" IS NOT NULL AND start>=0 AND "end">start) '
                        'OR (NOT active AND start IS NULL AND "end" IS NULL)', name="preparation_unit_range"),
    )


class UnitCodeDraft(Base):
    __tablename__ = "unit_code_drafts"
    unit_id: Mapped[str] = mapped_column(ForeignKey("preparation_units.id"), primary_key=True)
    language: Mapped[str] = mapped_column(String(16), primary_key=True)
    code_text: Mapped[str] = mapped_column(Text, default="")
    code_hash: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    source_unit_revision: Mapped[int] = mapped_column(Integer)
    verbalization_text: Mapped[str | None] = mapped_column(Text)
    verbalization_code_hash: Mapped[str | None] = mapped_column(String(64))
    verbalization_unit_revision: Mapped[int | None] = mapped_column(Integer)
    generator_version: Mapped[str | None] = mapped_column(Text)
    vocabulary_version: Mapped[str | None] = mapped_column(Text)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("language IN ('l4','scasp')", name="unit_code_language"),
        CheckConstraint("revision >= 0 AND source_unit_revision >= 0", name="unit_code_revision"),
    )
