"""Read-only API checks for the 千灯·古镇 shared baseline task pool."""
import json
import urllib.error
import urllib.request

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Community, Event, Patient, Task, User
from app.security import token_for


BASE = "http://localhost:8000/api/v1"


def call(method, path, user, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Authorization": "Bearer " + token_for(user), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


with SessionLocal() as db:
    site = db.scalar(select(Community).where(Community.code == "S171"))
    event = db.scalar(select(Event).where(Event.name == "基线随访（名单导入）"))
    doctors = db.scalars(select(User).where(User.community_id == site.id, User.role == "staff")).all()
    outsider = db.scalar(select(User).where(User.role == "staff", User.community_id != site.id))
    pool = db.scalars(select(Task).join(Patient).where(
        Patient.community_id == site.id, Task.event_id == event.id)).all()
    assert len(pool) == 14 and all(t.is_shared and t.assigned_user_id is None for t in pool)
    ids = {task.id for task in pool}
    counts = []
    for doctor in doctors:
        status, items = call("GET", "/tasks?event_id=" + event.id, doctor)
        assert status == 200
        visible = {item["id"] for item in items if item["id"] in ids}
        assert visible == ids
        counts.append(len(visible))
    status, items = call("GET", "/tasks?event_id=" + event.id, outsider)
    assert status == 200 and not ids.intersection(item["id"] for item in items)
    status, _ = call("POST", "/followups", outsider,
                     {"task_id": pool[0].id, "consent_confirmed": True})
    assert status == 403
    print(json.dumps({"site": site.code, "tasks": len(pool),
                      "visible_to_each_doctor": counts, "other_site_create_status": status}))
