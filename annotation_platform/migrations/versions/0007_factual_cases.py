"""Add the administrator's factual case and current verifier judgment."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factual_cases",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("facts", sa.Text(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("label", sa.String(3), nullable=False),
        sa.Column("ready", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("llm_review", sa.JSON(none_as_null=True), nullable=True),
        sa.CheckConstraint("label IN ('yes', 'no')", name="factual_case_label"),
    )


def downgrade() -> None:
    op.drop_table("factual_cases")
