"""Make followup_record_tasks the sole record-to-task relationship."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = depends_on = None


def upgrade():
    # Preserve ordered rosters even if the old column disagrees with them.
    op.execute("""INSERT INTO followup_record_tasks (record_id, task_id, sort_order)
                  SELECT r.id, r.task_id, 0 FROM followup_records r
                  WHERE r.kind = 'patient' AND r.task_id IS NOT NULL
                    AND NOT EXISTS (SELECT 1 FROM followup_record_tasks rt
                                    WHERE rt.record_id = r.id)""")
    with op.batch_alter_table("followup_records") as batch:
        batch.drop_constraint("record_kind_fields", type_="check")
        batch.drop_column("task_id")
        batch.create_check_constraint("record_kind_fields",
            "(kind = 'patient' AND group_round IS NULL) OR "
            "(kind = 'group' AND community_id IS NOT NULL AND group_round IS NOT NULL AND group_round BETWEEN 1 AND 5)")


def downgrade():
    with op.batch_alter_table("followup_records") as batch:
        batch.add_column(sa.Column("task_id", sa.String(36), nullable=True))
        batch.create_foreign_key("followup_records_task_id_fkey", "followup_tasks", ["task_id"], ["id"])
    op.execute("""UPDATE followup_records SET task_id = (
                    SELECT rt.task_id FROM followup_record_tasks rt
                    WHERE rt.record_id = followup_records.id ORDER BY rt.sort_order LIMIT 1)
                  WHERE kind = 'patient'""")
    with op.batch_alter_table("followup_records") as batch:
        batch.drop_constraint("record_kind_fields", type_="check")
        batch.create_check_constraint("record_kind_fields",
            "(kind = 'patient' AND task_id IS NOT NULL AND group_round IS NULL) OR "
            "(kind = 'group' AND task_id IS NULL AND community_id IS NOT NULL AND group_round BETWEEN 1 AND 5)")
