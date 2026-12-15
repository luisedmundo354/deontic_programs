"""Add the case fact review presentation and optional per-case context."""

import sqlalchemy as sa
from alembic import op


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("review_type", sa.String(24), nullable=False,
                                        server_default="rule_representation"))
    op.create_check_constraint("document_review_type", "documents",
                               "review_type IN ('rule_representation','uscis_fact_support')")
    op.add_column("review_items", sa.Column("review_context", sa.JSON(), nullable=True))


def downgrade() -> None:
    connection = op.get_bind()
    stored_context = connection.scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM documents WHERE review_type = 'uscis_fact_support')
            OR EXISTS (SELECT 1 FROM review_items WHERE review_context IS NOT NULL)
    """))
    if stored_context:
        raise RuntimeError("Preserve the imported case review material before downgrading.")
    op.drop_column("review_items", "review_context")
    op.drop_constraint("document_review_type", "documents", type_="check")
    op.drop_column("documents", "review_type")
