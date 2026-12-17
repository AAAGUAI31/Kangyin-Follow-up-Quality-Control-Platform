"""Global patient identities and site-specific follow-up assignments."""
from collections import defaultdict
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = depends_on = None
naming = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def unique_name(db, table, cols):
    for constraint in sa.inspect(db).get_unique_constraints(table):
        if constraint["column_names"] == cols:
            return constraint["name"] or f"uq_{table}_{cols[0]}"
    raise RuntimeError(f"Missing unique constraint on {table} {cols}")


def upgrade():
    db = op.get_bind()
    groups = defaultdict(list)
    for row in db.execute(sa.text("SELECT id,community_id,patient_code,name,sex FROM patients ORDER BY id")).mappings():
        groups[row["patient_code"].strip()].append(row)
    conflicts = []
    for code, group in groups.items():
        if (not code or len({p["name"].strip() for p in group}) > 1
                or len({p["sex"].strip() for p in group if p["sex"] and p["sex"].strip()}) > 1
                or len({p["community_id"] for p in group}) != len(group)):
            conflicts.append(f"{code!r} ({','.join(p['community_id'] for p in group)})")
    if conflicts:
        raise RuntimeError("患者编号或身份冲突，须先核对编号与站点 ID：" + "；".join(conflicts))

    task_key = unique_name(db, "followup_tasks", ["event_id", "patient_id"])
    patient_key = unique_name(db, "patients", ["community_id", "patient_code"])
    op.add_column("followup_tasks", sa.Column("community_id", sa.String(36)))
    op.execute("""UPDATE followup_tasks SET community_id = (
        SELECT community_id FROM patients WHERE patients.id = followup_tasks.patient_id)""")
    # Stage the old assignments before removing single-doctor and binary completion fields.
    assignments = db.execute(sa.text("""SELECT id AS task_id, assigned_user_id AS user_id
        FROM followup_tasks WHERE NOT is_shared AND assigned_user_id IS NOT NULL""")).mappings().all()
    with op.batch_alter_table("followup_tasks", naming_convention=naming) as batch:
        batch.drop_constraint(task_key, type_="unique")
        batch.alter_column("community_id", existing_type=sa.String(36), nullable=False)
        batch.create_foreign_key("fk_task_site", "communities", ["community_id"], ["id"])
        for col in ("assigned_user_id", "status", "effective_record_id"):
            batch.drop_column(col)
        batch.create_unique_constraint("uq_task_scope", ["event_id", "patient_id", "community_id"])

    memberships = []
    for code, group in groups.items():
        pid = group[0]["id"]
        sex = next((p["sex"].strip() for p in group if p["sex"] and p["sex"].strip()), None)
        for p in group:
            memberships.append(dict(patient_id=pid, community_id=p["community_id"]))
            if p["id"] != pid:
                db.execute(sa.text("UPDATE followup_tasks SET patient_id=:pid WHERE patient_id=:old"),
                           dict(pid=pid, old=p["id"]))
                db.execute(sa.text("DELETE FROM patients WHERE id=:id"), dict(id=p["id"]))
        if code != group[0]["patient_code"] or sex != group[0]["sex"]:
            db.execute(sa.text("UPDATE patients SET patient_code=:code, sex=:sex WHERE id=:pid"),
                       dict(code=code, sex=sex, pid=pid))
    with op.batch_alter_table("patients", naming_convention=naming) as batch:
        batch.drop_constraint(patient_key, type_="unique")
        batch.drop_column("community_id")
        batch.create_unique_constraint("uq_patient_code", ["patient_code"])
    sites = op.create_table("patient_communities",
        sa.Column("patient_id", sa.String(36), sa.ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("community_id", sa.String(36), sa.ForeignKey("communities.id"), primary_key=True))
    if memberships:
        db.execute(sites.insert(), memberships)
    with op.batch_alter_table("followup_tasks") as batch:
        batch.create_foreign_key("fk_task_membership", "patient_communities",
                                 ["patient_id", "community_id"], ["patient_id", "community_id"])
    doctors = op.create_table("task_doctors",
        sa.Column("task_id", sa.String(36), sa.ForeignKey("followup_tasks.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True))
    op.create_index("ix_task_doctors_user_id", "task_doctors", ["user_id"])
    if assignments:
        db.execute(doctors.insert(), [dict(a) for a in assignments])


def downgrade():
    raise RuntimeError("全局患者可能已跨站或由多位医生管理，回退须恢复升级前的 0005 数据库备份")
