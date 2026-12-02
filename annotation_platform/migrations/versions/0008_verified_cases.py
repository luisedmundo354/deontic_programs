"""Add the verified LIFT case code, source coverage, and reviewed modules."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "verified_case_references",
        sa.Column("case_id", sa.String(64), sa.ForeignKey("factual_cases.id"), primary_key=True),
        sa.Column("parent_case_id", sa.String(64), sa.ForeignKey("factual_cases.id")),
        sa.Column("corpus_sha256", sa.String(64), nullable=False),
        sa.Column("case_content_sha256", sa.String(64), nullable=False),
        sa.Column("representations", sa.JSON(), nullable=False),
        sa.CheckConstraint("parent_case_id IS NULL OR parent_case_id <> case_id", name="verified_case_distinct_parent"),
    )
    op.create_index("ix_verified_case_references_parent_case_id", "verified_case_references", ["parent_case_id"])
    op.create_table(
        "verified_rule_modules",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("program_text", sa.Text(), nullable=False),
        sa.Column("verbalizations", sa.JSON(), nullable=False),
        sa.CheckConstraint("language IN ('scasp','l4')", name="verified_rule_module_language"),
    )
    op.create_table(
        "verified_coverage_sources",
        sa.Column("check_id", sa.String(100), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("check_label", sa.Text(), nullable=False),
        sa.Column("citation", sa.Text(), nullable=False),
        sa.Column("source_rule_id", sa.String(36), sa.ForeignKey("preparation_rules.id")),
        sa.Column("source_rule_text_sha256", sa.String(64)),
        sa.Column("source_unavailable", sa.Boolean(), nullable=False),
        sa.Column("module_ids", sa.JSON(), nullable=False),
        sa.CheckConstraint("position >= 0", name="verified_coverage_position"),
        sa.CheckConstraint(
            "(source_unavailable AND source_rule_id IS NULL AND source_rule_text_sha256 IS NULL) OR "
            "(NOT source_unavailable AND source_rule_id IS NOT NULL AND source_rule_text_sha256 IS NOT NULL)",
            name="verified_coverage_source_state",
        ),
    )
    op.create_index("ix_verified_coverage_sources_source_rule_id", "verified_coverage_sources", ["source_rule_id"])


def downgrade() -> None:
    op.drop_table("verified_coverage_sources")
    op.drop_table("verified_rule_modules")
    op.drop_table("verified_case_references")
