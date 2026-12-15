"""Allow linked Supported highlights and preserve existing review data."""

import sqlalchemy as sa
from alembic import op


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

SUPPORTED_LABELS = (
    "((side = 'source' AND label IN ('missing', 'incorrect', 'contradictory', 'supported')) OR "
    "(side = 'representation' AND label IN ('unsupported', 'contradictory', 'supported'))) AND "
    "(link_group IS NULL OR label IN ('contradictory', 'supported'))"
)
PREVIOUS_LABELS = (
    "((side = 'source' AND label IN ('missing', 'incorrect', 'contradictory')) OR "
    "(side = 'representation' AND label IN ('unsupported', 'contradictory'))) AND "
    "(link_group IS NULL OR label = 'contradictory')"
)


def upgrade() -> None:
    op.drop_constraint("span_label", "span_issues", type_="check")
    op.create_check_constraint("span_label", "span_issues", SUPPORTED_LABELS)


def downgrade() -> None:
    has_supported = op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM span_issues WHERE label = 'supported')"
    ))
    if has_supported:
        raise RuntimeError("Saved Supported highlights require the expanded label constraint.")
    op.drop_constraint("span_label", "span_issues", type_="check")
    op.create_check_constraint("span_label", "span_issues", PREVIOUS_LABELS)
