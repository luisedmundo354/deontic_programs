"""Clear mock judgments and require the approved annotation labels."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

PREVIOUS_LABELS = (
    "(side = 'source' AND label IN ('missing', 'incorrect')) OR "
    "(side = 'representation' AND label IN ('unsupported', 'incorrect'))"
)
ANNOTATION_LABELS = (
    "((side = 'source' AND label IN ('missing', 'incorrect', 'contradictory')) OR "
    "(side = 'representation' AND label IN ('unsupported', 'contradictory'))) AND "
    "(link_group IS NULL OR label = 'contradictory')"
)


def upgrade() -> None:
    op.execute("""
        UPDATE assignments SET status = 'assigned'
        WHERE status IN ('in_progress', 'submitted')
          AND id IN (SELECT assignment_id FROM reviews)
    """)
    op.execute("DELETE FROM span_issues")
    op.execute("DELETE FROM reviews")
    op.execute("""
        DELETE FROM audit_events
        WHERE assignment_id IS NOT NULL AND action IN ('submitted', 'reopened')
    """)
    op.drop_constraint("span_label", "span_issues", type_="check")
    op.create_check_constraint("span_label", "span_issues", ANNOTATION_LABELS)


def downgrade() -> None:
    has_judgments = op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM reviews) OR EXISTS (SELECT 1 FROM span_issues)"
    ))
    if has_judgments:
        raise RuntimeError("Saved judgments exist. Reapplying this migration would clear them.")
    op.drop_constraint("span_label", "span_issues", type_="check")
    op.create_check_constraint("span_label", "span_issues", PREVIOUS_LABELS)
