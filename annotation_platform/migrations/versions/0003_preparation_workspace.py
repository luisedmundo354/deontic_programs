"""Add isolated source preparation drafts; preserve existing annotation records."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "preparation_datasets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("key", sa.String(100), nullable=False, unique=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "preparation_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("preparation_datasets.id"), nullable=False),
        sa.Column("external_key", sa.Text(), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("section_key", sa.Text(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("disposition", sa.String(16), nullable=False),
        sa.Column("disposition_reason", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.UniqueConstraint("dataset_id", "external_key", name="preparation_rule_identity"),
        sa.CheckConstraint("revision >= 0", name="preparation_rule_revision"),
        sa.CheckConstraint("disposition IN ('included','skipped','excluded')", name="preparation_rule_disposition"),
        sa.CheckConstraint("disposition='included' OR length(trim(disposition_reason))>0", name="preparation_rule_reason"),
    )
    op.create_index("ix_preparation_rules_dataset_id", "preparation_rules", ["dataset_id"])
    op.create_index("ix_preparation_rules_source_key", "preparation_rules", ["source_key"])
    op.create_table(
        "encoding_references",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("preparation_datasets.id"), nullable=False),
        sa.Column("external_key", sa.Text(), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("module", sa.Text(), nullable=False),
        sa.Column("program_text", sa.Text(), nullable=False),
        sa.Column("program_hash", sa.String(64), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.UniqueConstraint("dataset_id", "external_key", name="encoding_reference_identity"),
        sa.CheckConstraint("language IN ('l4','scasp')", name="encoding_reference_language"),
    )
    op.create_index("ix_encoding_references_dataset_id", "encoding_references", ["dataset_id"])
    op.create_table(
        "rule_encoding_links",
        sa.Column("rule_id", sa.String(36), sa.ForeignKey("preparation_rules.id"), primary_key=True),
        sa.Column("reference_id", sa.String(36), sa.ForeignKey("encoding_references.id"), primary_key=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("source_spans", sa.JSON(), nullable=False),
        sa.CheckConstraint("role IN ('substantive','support')", name="rule_encoding_role"),
    )
    op.create_table(
        "preparation_units",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("rule_id", sa.String(36), sa.ForeignKey("preparation_rules.id"), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("start", sa.Integer()),
        sa.Column("end", sa.Integer()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rule_id", "slot", name="preparation_unit_slot"),
        sa.CheckConstraint("slot BETWEEN 1 AND 5", name="preparation_unit_slot_bounds"),
        sa.CheckConstraint("revision >= 0", name="preparation_unit_revision"),
        sa.CheckConstraint('(active AND start IS NOT NULL AND "end" IS NOT NULL AND start>=0 AND "end">start) '
                           'OR (NOT active AND start IS NULL AND "end" IS NULL)', name="preparation_unit_range"),
    )
    op.create_index("ix_preparation_units_rule_id", "preparation_units", ["rule_id"])
    op.create_table(
        "unit_code_drafts",
        sa.Column("unit_id", sa.String(36), sa.ForeignKey("preparation_units.id"), primary_key=True),
        sa.Column("language", sa.String(16), primary_key=True),
        sa.Column("code_text", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("source_unit_revision", sa.Integer(), nullable=False),
        sa.Column("verbalization_text", sa.Text()),
        sa.Column("verbalization_code_hash", sa.String(64)),
        sa.Column("verbalization_unit_revision", sa.Integer()),
        sa.Column("generator_version", sa.Text()),
        sa.Column("vocabulary_version", sa.Text()),
        sa.Column("generated_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("language IN ('l4','scasp')", name="unit_code_language"),
        sa.CheckConstraint("revision >= 0 AND source_unit_revision >= 0", name="unit_code_revision"),
    )


def downgrade():
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM preparation_datasets)")):
        raise RuntimeError("Refusing to discard preparation records. Restore a backup deliberately instead.")
    for table in ("unit_code_drafts", "preparation_units", "rule_encoding_links",
                  "encoding_references", "preparation_rules", "preparation_datasets"):
        op.drop_table(table)
