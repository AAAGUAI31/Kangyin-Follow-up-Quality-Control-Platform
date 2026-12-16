"""Exercise administrator configuration APIs with synthetic rows, then clean up."""
import uuid
from sqlalchemy import delete, select
from app.db import SessionLocal
from app.models import Audit, Event, Patient, Task, User
from smoke_test import call, login, wait_for_health
import os

def multipart(event_id, csv_text):
    boundary = "----task-import-" + uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="event_id"\r\n\r\n{event_id}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="tasks.csv"\r\nContent-Type: text/csv\r\n\r\n{csv_text}\r\n'
            f'--{boundary}--\r\n').encode("utf-8")
    return body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}

def main():
    wait_for_health()
    admin = login("aaaguai", os.environ["ADMIN_PASSWORD"])
    suffix = uuid.uuid4().hex[:10]
    event_name = "自动配置验收-" + suffix
    username = "teststaff_" + suffix
    patient_code = "TEST-" + suffix
    staff_password = uuid.uuid4().hex
    event_id = user_id = patient_id = None
    try:
        status, communities = call("GET", "/communities", admin)
        assert status == 200 and communities
        community = communities[0]
        status, event = call("POST", "/events", admin, {"name": event_name})
        assert status == 200, event
        event_id = event["id"]
        status, staff = call("POST", "/users", admin, {"community_id": community["id"], "username": username, "display_name": "测试医生", "password": staff_password})
        assert status == 200, staff
        user_id = staff["id"]
        status, doctors = call("GET", "/users?community_id=" + community["id"], admin)
        assert status == 200 and any(d["id"] == user_id for d in doctors)
        header = "community_code,patient_code,patient_name,doctor_username,sex,age\r\n"
        good_row = f'{community["code"]},{patient_code},测试患者,{username},男,50\r\n'
        bad_row = f'{community["code"]},BAD-{suffix},测试患者,missing_doctor,男,50\r\n'
        body, headers = multipart(event_id, header + good_row + bad_row)
        status, _ = call("POST", "/tasks/import", admin, body, headers)
        assert status == 422, "invalid batch was accepted"
        with SessionLocal() as db:
            assert not db.scalar(select(Patient).where(Patient.patient_code == patient_code)), "invalid batch partially committed"
        body, headers = multipart(event_id, header + good_row)
        status, result = call("POST", "/tasks/import", admin, body, headers)
        assert status == 200 and result["created_patients"] == 1 and result["created_tasks"] == 1, result
        status, again = call("POST", "/tasks/import", admin, body, headers)
        assert status == 200 and again["created_tasks"] == 0 and again["skipped_tasks"] == 1, again
        with SessionLocal() as db:
            patient_id = db.scalar(select(Patient.id).where(Patient.patient_code == patient_code))
        status, found = call("GET", "/tasks?event_id=" + event_id, admin)
        assert status == 200 and len(found) == 1 and found[0]["patient_id"] == patient_id
        staff_token = login(username, staff_password)
        status, own = call("GET", "/tasks?event_id=" + event_id, staff_token)
        assert status == 200 and len(own) == 1 and own[0]["assigned_user_id"] == user_id
        status, _ = call("POST", "/events", staff_token, {"name": "unauthorized"})
        assert status == 403
        print("PASS: event, staff, atomic CSV import, duplicate skip, task query, authorization")
    finally:
        with SessionLocal.begin() as db:
            if not patient_id:
                patient_id = db.scalar(select(Patient.id).where(Patient.patient_code == patient_code))
            if event_id:
                db.execute(delete(Task).where(Task.event_id == event_id))
            if patient_id:
                db.execute(delete(Patient).where(Patient.id == patient_id))
            if user_id:
                db.execute(delete(User).where(User.id == user_id))
            if event_id:
                db.execute(delete(Event).where(Event.id == event_id))
            targets = [value for value in (event_id, user_id, patient_id) if value]
            if targets:
                db.execute(delete(Audit).where(Audit.target_id.in_(targets)))
            if user_id:
                db.execute(delete(Audit).where(Audit.user_id == user_id))

if __name__ == "__main__": main()
