"""Allow a site's doctors to share a follow-up task."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("followup_tasks", sa.Column("is_shared", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("followup_tasks", "is_shared")
