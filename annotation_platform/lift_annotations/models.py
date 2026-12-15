"""Application-only records for prepared review items."""
import uuid
from datetime import datetime, timezone
from flask_login import UserMixin
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, false
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from .case_validation import AnswerLabel, CaseContent, CaseJudgment
from .review_batches import INFERENCE_REVIEW_DOCUMENT_ID
from .review_presentation import CaseReviewContext, PRESENTATIONS, RULE_REPRESENTATION, ReviewPresentation, ReviewType

INCLUSION_DECISIONS = ("included", "excluded")

def identifier():
    return str(uuid.uuid4())

def now():
    return datetime.now(timezone.utc)

class Base(DeclarativeBase):
    pass


class FactualCase(Base):
    __tablename__ = "factual_cases"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    facts: Mapped[str] = mapped_column(Text)
    query: Mapped[str] = mapped_column(Text)
    label: Mapped[AnswerLabel] = mapped_column(String(3))
    ready: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    llm_review: Mapped[CaseJudgment | None] = mapped_column(JSON(none_as_null=True))
    __table_args__ = (CheckConstraint("label IN ('yes', 'no')", name="factual_case_label"),)

    def content(self) -> CaseContent:
        return CaseContent(facts=self.facts, query=self.query, label=self.label)


class User(UserMixin, Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16), default="annotator")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (CheckConstraint("role IN ('admin','annotator')", name="user_role"),)
    @property
    def is_active(self):
        return self.active

class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    title: Mapped[str] = mapped_column(Text)
    source_label: Mapped[str] = mapped_column(Text, default="Demo dataset")
    position: Mapped[int] = mapped_column(Integer, default=0)
    review_type: Mapped[ReviewType] = mapped_column(String(24), default=RULE_REPRESENTATION,
                                                     server_default=RULE_REPRESENTATION)
    __table_args__ = (CheckConstraint("review_type IN ('rule_representation','uscis_fact_support')",
                                      name="document_review_type"),)

    @property
    def presentation(self) -> ReviewPresentation:
        return PRESENTATIONS[self.review_type]

class ReviewItem(Base):
    __tablename__ = "review_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    title: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer)
    source_text: Mapped[str] = mapped_column(Text)
    representation_text: Mapped[str] = mapped_column(Text)
    code: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(24), default="")
    content_hash: Mapped[str] = mapped_column(String(64))
    disposition: Mapped[str] = mapped_column(String(16), default="included")
    disposition_reason: Mapped[str] = mapped_column(Text, default="")
    review_context: Mapped[CaseReviewContext | None] = mapped_column(JSON(none_as_null=True), deferred=True)
    document: Mapped[Document] = relationship()
    __table_args__ = (
        CheckConstraint("disposition IN ('included','excluded')", name="item_disposition"),
        CheckConstraint("disposition='included' OR length(trim(disposition_reason))>0", name="item_disposition_reason"),
    )

    @property
    def is_aao_inference_review(self) -> bool:
        return self.document_id == INFERENCE_REVIEW_DOCUMENT_ID

class Assignment(Base):
    __tablename__ = "assignments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    item_id: Mapped[str] = mapped_column(ForeignKey("review_items.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="assigned")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    item: Mapped[ReviewItem] = relationship()
    review: Mapped["Review | None"] = relationship(back_populates="assignment", uselist=False)
    __table_args__ = (
        UniqueConstraint("item_id", "user_id", name="unique_assignment"),
        CheckConstraint("status IN ('assigned','in_progress','submitted','deferred','withdrawn')", name="assignment_status"),
    )

class Review(Base):
    __tablename__ = "reviews"
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id"), primary_key=True)
    rating: Mapped[int | None] = mapped_column(Integer)
    cannot_assess: Mapped[bool] = mapped_column(Boolean, default=False)
    comment: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submission_token: Mapped[str | None] = mapped_column(String(36), unique=True)
    assignment: Mapped[Assignment] = relationship(back_populates="review")
    issues: Mapped[list["SpanIssue"]] = relationship(cascade="all, delete-orphan", order_by="SpanIssue.start")
    __table_args__ = (
        CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="review_rating"),
        CheckConstraint("revision>=0", name="review_revision"),
    )

class SpanIssue(Base):
    __tablename__ = "span_issues"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.assignment_id"), index=True)
    side: Mapped[str] = mapped_column(String(16))
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(String(24))
    comment: Mapped[str] = mapped_column(Text, default="")
    link_group: Mapped[str | None] = mapped_column(String(36))
    __table_args__ = (
        CheckConstraint("side IN ('source','representation')", name="span_side"),
        CheckConstraint("start>=0 AND \"end\">start", name="span_range"),
        CheckConstraint(
            "((side = 'source' AND label IN ('missing', 'incorrect', 'contradictory', 'supported')) OR "
            "(side = 'representation' AND label IN ('unsupported', 'contradictory', 'supported'))) AND "
            "(link_group IS NULL OR label IN ('contradictory', 'supported'))",
            name="span_label",
        ),
    )

class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    assignment_id: Mapped[str | None] = mapped_column(ForeignKey("assignments.id"), index=True)
    action: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
