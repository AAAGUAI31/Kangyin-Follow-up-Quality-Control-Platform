"""Global completion is derived from distinct archived patient visits, never assignments."""
from collections import defaultdict

from sqlalchemy import select, func, or_, and_
from .models import Task, Patient, Record, RecordTask, TaskDoctor, Community, User, Event

TARGET = 6


def eligible(user_id, site_id):
    assigned = select(TaskDoctor.task_id).where(TaskDoctor.task_id == Task.id,
                                                TaskDoctor.user_id == user_id).correlate(Task).exists()
    return and_(Task.community_id == site_id, or_(Task.is_shared.is_(True), assigned))


def visits():
    return (select(Task.patient_id.label("pid"), Record.id.label("rid"), func.min(Task.id).label("tid"))
            .select_from(RecordTask).join(Task, Task.id == RecordTask.task_id)
            .join(Record, Record.id == RecordTask.record_id)
            .where(Record.deleted_at.is_(None), Record.kind == "patient", Record.draft_state == "finalized",
                   Record.completed_at.is_not(None), Record.upload_status == "uploaded")
            .group_by(Task.patient_id, Record.id))


def counts(patient_ids=None):
    q = visits()
    if patient_ids is not None:
        q = q.where(Task.patient_id.in_(patient_ids))
    pairs = q.subquery()
    return select(pairs.c.pid, func.count().label("n")).group_by(pairs.c.pid)


def progress(n):
    done = min(n, TARGET)
    state = "completed" if done == TARGET else "in_progress" if done else "not_started"
    return dict(completed_visits=done, required_visits=TARGET, remaining_visits=TARGET-done,
                progress_percent=round(done*100/TARGET, 2), progress_status=state,
                status="completed" if done == TARGET else "pending")


def matches(n, status):
    return not status or status in (str(n), progress(n)["status"], progress(n)["progress_status"])


def task_rows(db, user, event=None, site=None, doctor=None, status=None):
    q = (select(Task, Patient, Community.name, Event.name).select_from(Task)
         .join(Patient, Patient.id == Task.patient_id).join(Community, Task.community_id == Community.id)
         .join(Event, Task.event_id == Event.id))
    if user.role != "admin":
        q = q.where(eligible(user.id, user.community_id))
    if site:
        q = q.where(Task.community_id == site)
    if event:
        q = q.where(Task.event_id == event)
    if doctor:
        q = q.where(eligible(doctor, select(User.community_id).where(User.id == doctor).scalar_subquery()))
    staff = defaultdict(list)
    assigned = defaultdict(list)
    for uid, cid, name in db.execute(select(User.id, User.community_id, User.display_name)
                                     .where(User.role == "staff").order_by(User.display_name, User.id)):
        staff[cid].append(dict(id=uid, name=name))
    for tid, uid, name in db.execute(select(TaskDoctor.task_id, User.id, User.display_name)
                                     .join(User, User.id == TaskDoctor.user_id).order_by(User.display_name, User.id)):
        assigned[tid].append(dict(id=uid, name=name))
    totals = dict(db.execute(counts()).all())
    result = []
    for t, p, community, activity in db.execute(q.order_by(Patient.patient_code, Event.name, Task.id)):
        info = progress(totals.get(p.id, 0))
        if not matches(info["completed_visits"], status):
            continue
        doctors = staff[t.community_id] if t.is_shared else assigned[t.id]
        result.append(dict(id=t.id, event_id=t.event_id, event_name=activity, community_id=t.community_id,
                           community_name=community, patient_id=p.id, patient_code=p.patient_code,
                           patient_name=p.name, sex=p.sex, age=p.age, is_shared=t.is_shared,
                           actual_visits=totals.get(p.id,0), doctors=doctors, assigned_user_id=doctors[0]["id"] if len(doctors)==1 else None,
                           doctor_name="、".join(d["name"] for d in doctors) or "未分配", **info))
    return result


def summarize(rows):
    values = {r["patient_id"]: r["completed_visits"] for r in rows}.values()
    total, done, started = len(values), sum(values), sum(n > 0 for n in values)
    complete = sum(n == TARGET for n in values)
    return dict(total=total, completed=complete, pending=total-complete,
                not_started=total-started, in_progress=started-complete,
                planned_visits=total*TARGET, completed_visits=done, remaining_visits=total*TARGET-done,
                completion_rate=round(100*complete/total, 2) if total else 0,
                visit_rate=round(100*done/(total*TARGET), 2) if total else 0,
                distribution=[sum(v == i for v in values) for i in range(TARGET+1)])
