"""Create the 14 shared baseline tasks for 千灯·古镇 (S171)."""
import argparse
import json

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import PatientCommunity, TaskDoctor, Audit, Community, Event, Patient, Task, User


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    with SessionLocal.begin() as db:
        site = db.scalar(select(Community).where(Community.code == "S171"))
        event = db.scalar(select(Event).where(Event.name == "基线随访（名单导入）"))
        if not site or site.name != "千灯·古镇" or not event:
            raise RuntimeError("站点或基线活动不匹配")
        doctors = db.scalars(select(User).where(User.community_id == site.id, User.role == "staff")).all()
        if {doctor.display_name for doctor in doctors} != {"范志豪", "张欣怡"}:
            raise RuntimeError("站点医生名单不匹配")
        patients = db.scalars(select(Patient).join(PatientCommunity).where(PatientCommunity.community_id == site.id)).all()
        if len(patients) != 14:
            raise RuntimeError(f"预期 14 位患者，实际 {len(patients)} 位")
        existing = {task.patient_id: task for task in db.scalars(
            select(Task).where(Task.community_id==site.id, Task.event_id == event.id, Task.patient_id.in_([p.id for p in patients]))
        )}
        if any(not task.is_shared for task in existing.values()):
            raise RuntimeError("已有非共享任务，请人工核对后处理")
        missing = [patient for patient in patients if patient.id not in existing]
        if args.apply:
            db.add_all(Task(event_id=event.id, patient_id=patient.id, is_shared=True,
                            community_id=site.id) for patient in missing)
            if missing:
                administrator = db.scalar(select(User).where(User.role == "admin"))
                db.add(Audit(user_id=administrator.id if administrator else None,
                             action="enable_shared_site", target_id=site.id))
        print(json.dumps({"site": site.code, "doctors": len(doctors), "patients": len(patients),
                          "existing_shared_tasks": len(existing), "tasks_to_create": len(missing),
                          "applied": args.apply}, ensure_ascii=False))


if __name__ == "__main__":
    main()
