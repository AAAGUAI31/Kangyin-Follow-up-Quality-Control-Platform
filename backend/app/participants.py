"""Ordered participants shared by drafts, follow-up queries and CSV."""
from fastapi import HTTPException
from sqlalchemy import select
from .progress import counts, eligible, TARGET
from .models import RecordTask, Task, Patient, Record, Community, User


def first_task_id():
    """One row per recording for legacy display fields, independent of search filters."""
    return (select(RecordTask.task_id).where(RecordTask.record_id == Record.id)
            .order_by(RecordTask.sort_order).limit(1).correlate(Record).scalar_subquery())


def link_tasks(db, record, ids):
    if (record.kind == "patient") != bool(ids):
        raise ValueError("Only patient recordings require a nonempty task list")
    db.add_all(RecordTask(record_id=record.id, task_id=tid, sort_order=i)
               for i, tid in enumerate(ids))


def rosters(db, ids):
    result = {rid: {"task_ids": [], "patients": []} for rid in ids}
    for start in range(0, len(ids), 500):
        query = (select(RecordTask.record_id, Task.id, Patient.id, Patient.name, Patient.patient_code)
                 .select_from(RecordTask).join(Task, Task.id == RecordTask.task_id)
                 .join(Patient, Patient.id == Task.patient_id)
                 .where(RecordTask.record_id.in_(ids[start:start+500]))
                 .order_by(RecordTask.record_id, RecordTask.sort_order))
        for rid, tid, pid, name, code in db.execute(query):
            result[rid]["task_ids"].append(tid)
            result[rid]["patients"].append(dict(task_id=tid, patient_id=pid,
                                                patient_name=name, patient_code=code))
    return result


def validate_tasks(db, ids, user, lock=False):
    if ids and len(ids) > 3:
        raise HTTPException(422, "每次随访最多选择 3 名患者")
    if not ids or len(ids) != len(set(ids)):
        raise HTTPException(422, "请选择患者且不可重复选择")
    q = select(Task, Patient).join(Patient, Patient.id == Task.patient_id).where(Task.id.in_(ids))
    if lock:
        # Serialize competing visits across every site/event; read totals AFTER the lock.
        q = q.order_by(Patient.id).with_for_update(of=Patient).execution_options(populate_existing=True)
    rows = db.execute(q).all()
    patients = {p.id: p for t,p in rows}
    if (len(patients) != len(ids) or len({(t.event_id,t.community_id) for t,p in rows}) != 1):
        raise HTTPException(422, "请选择同一站点和活动下的不同患者")
    if user.role != "admin":
        allowed = db.scalars(select(Task.id).where(Task.id.in_(ids), eligible(user.id, user.community_id))).all()
        if len(allowed) != len(ids):
            raise HTTPException(403, "无权访问患者任务")
    totals = dict(db.execute(counts(list(patients))).all())
    conflicts = [f"{p.name}（{p.patient_code}）" for p in patients.values() if totals.get(p.id, 0) >= TARGET]
    if conflicts:
        raise HTTPException(409, "以下患者已完成六次随访：" + "、".join(conflicts))
    return [t for t,p in rows]


def matching_participant(*conditions):
    return (select(RecordTask.record_id).join(Task, Task.id == RecordTask.task_id)
            .join(Patient, Patient.id == Task.patient_id)
            .where(RecordTask.record_id == Record.id, *conditions).correlate(Record, Community, User).exists())


def can_read(user):
    return ((Record.staff_id == user.id) & matching_participant()
            & ~matching_participant(~eligible(user.id, user.community_id)))
