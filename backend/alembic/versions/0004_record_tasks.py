"""Link each patient recording to its ordered follow-up tasks."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = depends_on = None


def upgrade():
    op.create_table("followup_record_tasks",
        sa.Column("record_id", sa.String(36), sa.ForeignKey("followup_records.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("followup_tasks.id"), primary_key=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.UniqueConstraint("record_id", "sort_order"))
    op.create_index("ix_followup_record_tasks_task_id", "followup_record_tasks", ["task_id"])
    op.execute("""INSERT INTO followup_record_tasks (record_id, task_id, sort_order)
                  SELECT id, task_id, 0 FROM followup_records WHERE task_id IS NOT NULL""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM followup_record_tasks WHERE sort_order > 0")):
        raise RuntimeError("Cannot discard multi-patient recording links")
    op.drop_table("followup_record_tasks")
