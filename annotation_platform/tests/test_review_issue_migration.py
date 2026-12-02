"""The annotation cutover clears judgments and preserves their inputs."""

import uuid

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lift_annotations.manage import migration_config
from lift_annotations.models import Assignment, AuditEvent, Review, ReviewItem, SpanIssue
from lift_annotations.preparation.models import UnitCodeDraft
from lift_annotations.preparation.package import digest


def input_records(session):
    tables = (
        "users", "documents", "review_items", "preparation_datasets", "preparation_rules",
        "preparation_units", "encoding_references", "rule_encoding_links", "unit_code_drafts",
    )
    records = {
        table: session.scalars(text(f"SELECT to_jsonb(row) FROM {table} AS row ORDER BY to_jsonb(row)")).all()
        for table in tables
    }
    records["assignments"] = session.scalars(text(
        "SELECT to_jsonb(row) - 'status' FROM assignments AS row ORDER BY id"
    )).all()
    records["audit_events"] = session.scalars(text("""
        SELECT to_jsonb(row) FROM audit_events AS row
        WHERE NOT (assignment_id IS NOT NULL AND action IN ('submitted', 'reopened'))
        ORDER BY id
    """)).all()
    return records


def test_mock_cutover_preserves_annotated_inputs_and_new_judgments(app, prepared, assignment_id):
    engine = app.extensions["annotation_engine"]
    fixture_ids = app.config["FIXTURE_IDS"]
    with app.app_context():
        config = migration_config()
        command.downgrade(config, "0005")

        with Session(engine) as session:
            original_item = session.get(ReviewItem, fixture_ids["item"])
            another_item = ReviewItem(
                document_id=original_item.document_id, title="Another real rule", position=1,
                source_text=original_item.source_text, representation_text=original_item.representation_text,
                code=original_item.code, language=original_item.language, content_hash=original_item.content_hash,
            )
            session.add(another_item)
            session.flush()
            submitted = session.get(Assignment, assignment_id)
            draft = session.get(Assignment, fixture_ids["assignments"]["other"])
            deferred = Assignment(user_id=submitted.user_id, item_id=another_item.id)
            withdrawn = Assignment(user_id=draft.user_id, item_id=another_item.id)
            session.add_all([deferred, withdrawn])
            session.flush()
            for assignment, status in zip(
                (submitted, draft, deferred, withdrawn), ("submitted", "in_progress", "deferred", "withdrawn")
            ):
                assignment.status = status
                review = Review(assignment=assignment, rating=4, revision=2, comment="Mock comment")
                review.issues.append(SpanIssue(
                    id=str(uuid.uuid4()), side="representation", start=0, end=6, quote="Before",
                    label="incorrect", comment="Mock note", link_group=str(uuid.uuid4()),
                ))
                session.add(review)
            for action in ("submitted", "reopened", "assignment_updated"):
                session.add(AuditEvent(assignment_id=submitted.id, action=action, payload={"example": action}))
            for language, code in (("l4", "DECLARE Flight"), ("scasp", "flight(case).")):
                session.add(UnitCodeDraft(
                    unit_id=prepared["unit"], language=language, code_text=code, code_hash=digest(code),
                    revision=1, source_unit_revision=0, verbalization_text="Preserved verbalization.",
                    verbalization_code_hash=digest(code), verbalization_unit_revision=0, generator_version="test",
                ))
            session.commit()
            before = input_records(session)
            expected_assignments = {
                submitted.id: "assigned", draft.id: "assigned", deferred.id: "deferred", withdrawn.id: "withdrawn",
            }

        command.upgrade(config, "0006")
        with Session(engine) as session:
            assert session.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
            assert session.scalars(select(Review)).all() == []
            assert session.scalars(select(SpanIssue)).all() == []
            assert session.scalars(select(AuditEvent.id).where(
                AuditEvent.action.in_(("submitted", "reopened"))
            )).all() == []
            assert dict(session.execute(select(Assignment.id, Assignment.status)).tuples().all()) == expected_assignments
            assert input_records(session) == before
            session.add(Review(assignment_id=assignment_id, rating=5, revision=1, comment="New judgment"))
            session.commit()

        command.upgrade(config, "0006")
        with pytest.raises(RuntimeError, match="Saved judgments exist"):
            command.downgrade(config, "0005")
        with Session(engine) as session:
            assert session.get(Review, assignment_id).comment == "New judgment"
            session.add(SpanIssue(
                id=str(uuid.uuid4()), review_id=assignment_id, side="source", start=0, end=6, quote="Before",
                label="missing", comment="", link_group=str(uuid.uuid4()),
            ))
            with pytest.raises(IntegrityError, match="span_label"):
                session.flush()
