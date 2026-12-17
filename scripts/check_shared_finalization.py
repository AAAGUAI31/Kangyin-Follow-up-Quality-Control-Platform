"""Rollback-only check that two doctors can contribute to the same patient."""
from fastapi import HTTPException
from sqlalchemy import select

from app.db import SessionLocal
from app.progress import counts
from app.participants import link_tasks
from app.main import Finalize, allowed, finalize
from app.models import Community, Event, Patient, Record, Task, User, now


with SessionLocal() as db:
    site = db.scalar(select(Community).where(Community.code == "S171"))
    event = db.scalar(select(Event).where(Event.name == "基线随访（名单导入）"))
    doctors = db.scalars(select(User).where(User.community_id == site.id, User.role == "staff")
                         .order_by(User.username)).all()
    totals = dict(db.execute(counts()).all())
    pool = db.scalars(select(Task).join(Patient).where(
        Task.community_id == site.id, Task.event_id == event.id,
        Task.is_shared.is_(True)))
    task = next(t for t in pool if totals.get(t.patient_id, 0) <= 4)
    assert task and len(doctors) == 2
    original_task_id = task.id
    initial = totals.get(task.patient_id,0)
    records = []
    for doctor in doctors:
        record = Record(staff_id=doctor.id, created_by=doctor.id,
                        consent_recorded_at=now(), upload_status="uploaded")
        db.add(record)
        records.append(record)
    db.flush()
    for record in records:
        link_tasks(db, record, [task.id])
    db.commit = db.flush  # Keep all writes in this transaction; finally rolls it back.
    try:
        result = finalize(records[0].id, Finalize(duration_seconds=1), db, doctors[0])
        assert result["id"] == records[0].id
        finalize(records[1].id, Finalize(duration_seconds=1), db, doctors[1])
        assert dict(db.execute(counts()).all())[task.patient_id] == initial+2
        try:
            allowed(db, doctors[1], records[0])
            raise AssertionError("other doctor read the winning record")
        except HTTPException as error:
            assert error.status_code == 403
    finally:
        db.rollback()

with SessionLocal() as db:
    task = db.get(Task, original_task_id)
    assert dict(db.execute(counts()).all()).get(task.patient_id,0) == initial
print("PASS: shared visits accumulate independently, privacy and rollback verified")
