"""Group recordings and resumable audio chunks."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

def upgrade():
    op.alter_column("followup_records", "task_id", existing_type=sa.String(36), nullable=True)
    op.add_column("followup_records", sa.Column("kind", sa.String(16), nullable=False, server_default="patient"))
    op.add_column("followup_records", sa.Column("community_id", sa.String(36), sa.ForeignKey("communities.id")))
    op.add_column("followup_records", sa.Column("group_round", sa.Integer()))
    op.add_column("followup_records", sa.Column("draft_state", sa.String(16), nullable=False, server_default="finalized"))
    op.add_column("followup_records", sa.Column("device_id", sa.String(80)))
    op.create_check_constraint("record_kind_fields", "followup_records", "(kind = 'patient' AND task_id IS NOT NULL AND group_round IS NULL) OR (kind = 'group' AND task_id IS NULL AND community_id IS NOT NULL AND group_round BETWEEN 1 AND 5)")
    op.create_index("one_active_draft_per_staff", "followup_records", ["staff_id"], unique=True, postgresql_where=sa.text("draft_state IN ('draft', 'ending')"))
    op.create_table("audio_chunks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("record_id", sa.String(36), sa.ForeignKey("followup_records.id"), nullable=False),
        sa.Column("segment_no", sa.Integer(), nullable=False),
        sa.Column("chunk_no", sa.Integer(), nullable=False),
        sa.Column("audio_key", sa.String(180), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("mime", sa.String(80), nullable=False),
        sa.UniqueConstraint("record_id", "segment_no", "chunk_no"))

def downgrade():
    op.drop_table("audio_chunks")
    op.drop_index("one_active_draft_per_staff", table_name="followup_records")
    op.drop_constraint("record_kind_fields", "followup_records", type_="check")
    for column in ("device_id", "draft_state", "group_round", "community_id", "kind"):
        op.drop_column("followup_records", column)
    op.alter_column("followup_records", "task_id", existing_type=sa.String(36), nullable=False)
