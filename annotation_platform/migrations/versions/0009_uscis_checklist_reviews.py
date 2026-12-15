"""Store SIJ source checklist judgments separately from LIFT annotations."""

import sqlalchemy as sa
from alembic import op


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "uscis_checklist_reviews",
        sa.Column("case_number", sa.String(32), primary_key=True),
        sa.Column("reviewer_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("element_reviews", sa.JSON(), nullable=False),
        sa.CheckConstraint("revision >= 0", name="uscis_checklist_revision"),
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM uscis_checklist_reviews)")):
        raise RuntimeError("Saved USCIS checklist reviews must be preserved before downgrading.")
    op.drop_table("uscis_checklist_reviews")
