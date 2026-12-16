"""Idempotent, transactional import of a validated registry staging file."""
import argparse
import json
import secrets
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Audit, Community, Event, Patient, Task, User
from app.security import hash_password


def get_or_create(db, model, criteria, values, stats, label):
    obj = db.scalar(select(model).filter_by(**criteria))
    if obj:
        for field, value in values.items():
            if field == "password_hash" or (model is Task and (field in ("status", "effective_record_id") or
                (field == "assigned_user_id" and obj.is_shared and obj.status == "completed"))):
                continue
            if getattr(obj, field) != value:
                raise ValueError(f"{label} 已存在但 {field} 不一致：{criteria}")
        stats[label + "_existing"] += 1
        return obj
    obj = model(**criteria, **values)
    db.add(obj)
    db.flush()
    stats[label + "_created"] += 1
    return obj


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("staging")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--primary-doctor", choices=["范志豪", "张欣怡"])
    args = parser.parse_args()
    payload = json.loads(Path(args.staging).read_text(encoding="utf-8"))
    stats = Counter()
    with SessionLocal() as db:
        try:
            event = get_or_create(db, Event, {"name": "基线随访（名单导入）"}, {}, stats, "event")
            for site in payload["sites"]:
                community = get_or_create(db, Community, {"code": site["code"]},
                                          {"name": site["name"]}, stats, "community")
                doctors = []
                for index, name in enumerate(site["doctors"], 1):
                    doctor = get_or_create(
                        db, User, {"username": f"{site['code'].lower()}_doctor{index}"},
                        {"community_id": community.id, "display_name": name, "role": "staff",
                         "password_hash": hash_password(secrets.token_urlsafe(32))},
                        stats, "doctor")
                    doctors.append(doctor)
                for index, name in enumerate(site["nurses"], 1):
                    nurse = get_or_create(
                        db, User, {"username": f"{site['code'].lower()}_nurse{index}"},
                        {"community_id": community.id, "display_name": name, "role": "nurse",
                         "password_hash": hash_password(secrets.token_urlsafe(32))},
                        stats, "nurse")
                primary = doctors[0]
                if len(doctors) > 1:
                    primary = next((d for d in doctors if d.display_name == args.primary_doctor), None)
                    if primary is None:
                        stats["patients_shared_by_doctors"] += len(site["patients"])
                for row in site["patients"]:
                    patient = get_or_create(
                        db, Patient, {"community_id": community.id, "patient_code": row["code"]},
                        {"name": row["name"], "sex": row["sex"], "age": None},
                        stats, "patient")
                    get_or_create(db, Task, {"event_id": event.id, "patient_id": patient.id},
                                  {"assigned_user_id": primary.id if primary else None,
                                   "is_shared": primary is None, "status": "pending",
                                   "effective_record_id": None}, stats, "task")
            if stats["community_created"] or stats["patient_created"]:
                administrator = db.scalar(select(User).where(User.role == "admin"))
                db.add(Audit(user_id=administrator.id if administrator else None,
                             action="import_registry", target_id=event.id))
            if args.dry_run:
                db.rollback()
            else:
                db.commit()
                Path("/data/real-patient-data.marker").write_text(
                    "real patient registry imported; anonymous tunnel disabled\n", encoding="utf-8")
        except Exception:
            db.rollback()
            raise
    print(json.dumps({"dry_run": args.dry_run, **stats}, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
