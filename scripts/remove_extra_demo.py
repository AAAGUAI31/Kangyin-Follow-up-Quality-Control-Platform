"""Remove the old C01-C30 sample registry while retaining Excel sites and A01-A03."""
import argparse
import json

from sqlalchemy import delete, func, or_, select

from app.db import SessionLocal
from app.models import PatientCommunity, TaskDoctor, Audit, Community, Event, Job, Patient, Record, RecordTask, Task, Transcript, User
from app.storage import LocalStorage


FORMAL_CODES = {f"S{area}{station}" for area in range(11, 19) for station in range(1, 5)}
PREVIEW_CODES = {"A01", "A02", "A03"}
OLD_DEMO_CODES = {f"C{number:02d}" for number in range(1, 31)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    with SessionLocal() as db:
        communities = db.scalars(select(Community)).all()
        codes = {community.code for community in communities}
        if not FORMAL_CODES <= codes or not PREVIEW_CODES <= codes:
            raise RuntimeError("正式站点或三个保留的演示社区不完整，停止删除")
        to_remove = [community for community in communities
                     if community.code not in FORMAL_CODES | PREVIEW_CODES]
        if {community.code for community in to_remove} != OLD_DEMO_CODES:
            raise RuntimeError("待删除社区与预期 C01-C30 不一致，停止删除")
        site_ids = [community.id for community in to_remove]
        users = db.scalars(select(User).where(User.community_id.in_(site_ids))).all()
        patients = db.scalars(select(Patient).join(PatientCommunity).where(PatientCommunity.community_id.in_(site_ids)).distinct()).all()
        patient_ids = [patient.id for patient in patients]
        if db.scalar(select(PatientCommunity.patient_id).where(PatientCommunity.patient_id.in_(patient_ids),
                     PatientCommunity.community_id.not_in(site_ids))):
            raise RuntimeError("待删除患者跨站关联，停止删除")
        tasks = db.scalars(select(Task).where(Task.patient_id.in_(patient_ids))).all()
        task_ids = [task.id for task in tasks]
        linked_ids = select(RecordTask.record_id).where(RecordTask.task_id.in_(task_ids))
        if db.scalar(select(RecordTask.record_id).where(
                RecordTask.record_id.in_(linked_ids), RecordTask.task_id.not_in(task_ids))):
            raise RuntimeError("录音包含需保留的患者任务，停止删除")
        records = db.scalars(select(Record).where(Record.id.in_(linked_ids))).all()
        record_ids = [record.id for record in records]
        audio_keys = {record.audio_key for record in records if record.audio_key}
        other_audio_keys = set(db.scalars(select(Record.audio_key).where(
            Record.id.not_in(record_ids), Record.audio_key.is_not(None))).all())
        if audio_keys & other_audio_keys:
            raise RuntimeError("待删除录音仍被保留记录引用，停止删除")
        event = db.scalar(select(Event).where(Event.name == "演示随访活动 2026"))
        if not event or any(task.event_id != event.id for task in tasks):
            raise RuntimeError("演示任务与预期活动不一致，停止删除")
        if db.scalar(select(func.count()).select_from(Task).where(
                Task.event_id == event.id, Task.patient_id.not_in(patient_ids))):
            raise RuntimeError("演示活动仍有其他任务，停止删除")
        target_ids = site_ids + [user.id for user in users] + patient_ids + task_ids + record_ids + [event.id]
        report = {"communities": len(to_remove), "staff": len(users),
                  "patients": len(patients), "tasks": len(tasks), "records": len(records),
                  "audio_files": len(audio_keys), "event": event.name, "applied": args.apply}
        if not args.apply:
            print(json.dumps(report, ensure_ascii=False))
            return
        storage = LocalStorage()
        for key in audio_keys:
            path = storage.path(key)
            if not path.is_file():
                raise RuntimeError("待删除录音文件缺失，停止删除：" + key)
        user_ids = [user.id for user in users]
        db.execute(delete(Audit).where(or_(Audit.user_id.in_(user_ids), Audit.target_id.in_(target_ids))))
        if record_ids:
            db.execute(delete(Transcript).where(Transcript.record_id.in_(record_ids)))
            db.execute(delete(Job).where(Job.record_id.in_(record_ids)))
            db.execute(delete(Record).where(Record.id.in_(record_ids)))
        db.execute(delete(Task).where(Task.id.in_(task_ids)))
        db.execute(delete(Patient).where(Patient.id.in_(patient_ids)))
        db.execute(delete(User).where(User.id.in_(user_ids)))
        db.execute(delete(Community).where(Community.id.in_(site_ids)))
        db.execute(delete(Event).where(Event.id == event.id))
        administrator = db.scalar(select(User).where(User.role == "admin"))
        db.add(Audit(user_id=administrator.id if administrator else None,
                     action="remove_extra_demo", target_id=None))
        db.commit()

    for key in audio_keys:
        storage.path(key).unlink()
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
