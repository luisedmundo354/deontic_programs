"""The factual case migration is additive even with saved annotations."""

from alembic import command
from sqlalchemy import text
from sqlalchemy.orm import Session

from lift_annotations.manage import migration_config
from lift_annotations.models import Assignment, FactualCase, Review, SpanIssue, identifier


def test_upgrade_preserves_existing_annotation_records(app, prepared, assignment_id):
    engine = app.extensions["annotation_engine"]
    with app.app_context():
        config = migration_config()
        command.downgrade(config, "0006")
        with Session(engine) as session:
            assignment = session.get(Assignment, assignment_id)
            assignment.status = "submitted"
            review = Review(assignment=assignment, rating=5, comment="Preserve this judgment.")
            review.issues.append(
                SpanIssue(id=identifier(), side="representation", start=0, end=6, quote="Before", label="unsupported")
            )
            session.add(review)
            session.commit()
            tables = ("assignments", "reviews", "span_issues", "preparation_rules", "preparation_units", "encoding_references")
            snapshots = {
                table: session.scalars(text(f"SELECT to_jsonb(entry) FROM {table} AS entry ORDER BY to_jsonb(entry)")).all()
                for table in tables
            }
        command.upgrade(config, "0007")
        with Session(engine) as session:
            assert session.scalar(text("SELECT version_num FROM alembic_version")) == "0007"
            for table, snapshot in snapshots.items():
                assert session.scalars(
                    text(f"SELECT to_jsonb(entry) FROM {table} AS entry ORDER BY to_jsonb(entry)")
                ).all() == snapshot
            session.execute(text(
                "INSERT INTO factual_cases (id, facts, query, label) "
                "VALUES ('new-case', 'New facts', 'New question?', 'yes')"
            ))
            case_record = session.get(FactualCase, "new-case")
            assert case_record.ready is False and case_record.llm_review is None
