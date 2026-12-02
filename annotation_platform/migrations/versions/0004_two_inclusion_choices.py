"""Remove Skipped without reinterpreting existing research decisions."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    # Lock both decision tables before checking, so an old request cannot race us.
    connection.execute(sa.text("LOCK TABLE review_items, preparation_rules IN ACCESS EXCLUSIVE MODE"))
    for table in ("review_items", "preparation_rules"):
        count = connection.scalar(sa.text(f"SELECT count(*) FROM {table} WHERE disposition='skipped'"))
        if count:
            raise RuntimeError(f"{table} contains {count} skipped record(s). Resolve their decisions before upgrading.")
    for table, constraint in (("review_items", "item_disposition"),
                              ("preparation_rules", "preparation_rule_disposition")):
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(constraint, table, "disposition IN ('included','excluded')")


def downgrade():
    for table, constraint in (("review_items", "item_disposition"),
                              ("preparation_rules", "preparation_rule_disposition")):
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(constraint, table, "disposition IN ('included','skipped','excluded')")
