"""Allow admin audit events that are not tied to an assignment."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

def upgrade():
    op.alter_column("audit_events", "assignment_id", existing_type=sa.String(36), nullable=True)

def downgrade():
    count = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM audit_events WHERE assignment_id IS NULL"
    ))
    if count:
        raise RuntimeError("Preserve or explicitly migrate general audit history before downgrading.")
    op.alter_column("audit_events", "assignment_id", existing_type=sa.String(36), nullable=False)
