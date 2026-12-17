"""Idempotent fictional sample data for the local staff UI."""
import secrets
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.db import SessionLocal
from app.models import PatientCommunity, TaskDoctor, Community, Event, Patient, Task, User
from app.security import hash_password


SAMPLES = [
    ("A01", "演示·东湖社区", "demo_donghu", "李医生", [
        ("A01-P01", "张明华", "男", 68),
        ("A01-P02", "王秀兰", "女", 72),
        ("A01-P03", "陈国平", "男", 63),
    ]),
    ("A02", "演示·新城社区", "demo_xincheng", "周医生", [
        ("A02-P01", "刘桂芳", "女", 75),
        ("A02-P02", "赵建民", "男", 70),
        ("A02-P03", "孙玉珍", "女", 66),
    ]),
    ("A03", "演示·滨河社区", "demo_binhe", "吴医生", [
        ("A03-P01", "黄德福", "男", 81),
        ("A03-P02", "徐美英", "女", 69),
        ("A03-P03", "朱长青", "男", 74),
    ]),
]


def main():
    with SessionLocal.begin() as db:
        event = db.scalar(select(Event).where(Event.name == "本地体验样本"))
        if not event:
            event = Event(name="本地体验样本")
            db.add(event)
            db.flush()
        for code, community_name, username, doctor_name, patients in SAMPLES:
            community = db.scalar(select(Community).where(Community.code == code))
            if not community:
                community = Community(code=code, name=community_name)
                db.add(community)
                db.flush()
            doctor = db.scalar(select(User).where(User.username == username))
            if not doctor:
                doctor = User(community_id=community.id, username=username,
                              display_name=doctor_name, role="staff",
                              password_hash=hash_password(secrets.token_urlsafe(32)))
                db.add(doctor)
                db.flush()
            for patient_code, name, sex, age in patients:
                patient = db.scalar(select(Patient).where(
                    Patient.patient_code == patient_code))
                if not patient:
                    patient = Patient(patient_code=patient_code,
                                      name=name, sex=sex, age=age)
                    db.add(patient)
                    db.flush()
                if patient.name != name or patient.sex != sex:
                    raise ValueError("演示患者编号已被占用")
                if not db.get(PatientCommunity,(patient.id, community.id)):
                    db.add(PatientCommunity(patient_id=patient.id,community_id=community.id))
                    db.flush()
                task = db.scalar(select(Task).where(Task.community_id==community.id,
                    Task.event_id == event.id, Task.patient_id == patient.id))
                if not task:
                    task = Task(event_id=event.id, patient_id=patient.id,community_id=community.id)
                    db.add(task)
                    db.flush()
                if not db.get(TaskDoctor,(task.id,doctor.id)):
                    db.add(TaskDoctor(task_id=task.id,user_id=doctor.id))
    print("Ready: 3 fictional communities, 3 doctors, 9 patients, 9 tasks")


if __name__ == "__main__":
    main()
