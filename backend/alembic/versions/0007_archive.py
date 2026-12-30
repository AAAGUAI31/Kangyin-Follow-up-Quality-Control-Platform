"""Admin archive, original timestamps and immutable revision snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"


def upgrade():
    for col in [
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("revision", sa.Integer, nullable=False, server_default="0"),
        sa.Column("audio_floor", sa.Integer, nullable=False, server_default="0"),
        sa.Column("selected_version", sa.Integer),
        sa.Column("history", sa.JSON),
    ]:
        op.add_column("followup_records", col)
    op.execute("UPDATE followup_records SET archived_at=completed_at WHERE completed_at IS NOT NULL")


def downgrade():
    raise RuntimeError("Restore pre-upgrade backup to preserve versioned recordings")
