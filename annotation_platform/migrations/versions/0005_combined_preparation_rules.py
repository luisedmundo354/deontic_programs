"""Retain original passages while combined preparation rules become current."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("preparation_rules", sa.Column("superseded_by_id", sa.String(36), nullable=True))
    op.add_column("preparation_rules", sa.Column("combination", sa.JSON(), nullable=True))
    op.create_foreign_key("preparation_rule_successor", "preparation_rules", "preparation_rules",
                          ["superseded_by_id"], ["id"])
    op.create_index("ix_preparation_rules_superseded_by_id", "preparation_rules", ["superseded_by_id"])
    op.create_check_constraint("preparation_rule_not_self_superseded", "preparation_rules",
                               "superseded_by_id IS NULL OR superseded_by_id <> id")


def downgrade():
    count = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM preparation_rules WHERE superseded_by_id IS NOT NULL "
        "OR combination IS NOT NULL"
    ))
    if count:
        raise RuntimeError("Combined passages exist. Preserve and reverse their curation before downgrading.")
    op.drop_constraint("preparation_rule_not_self_superseded", "preparation_rules", type_="check")
    op.drop_index("ix_preparation_rules_superseded_by_id", table_name="preparation_rules")
    op.drop_constraint("preparation_rule_successor", "preparation_rules", type_="foreignkey")
    op.drop_column("preparation_rules", "combination")
    op.drop_column("preparation_rules", "superseded_by_id")
