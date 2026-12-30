import re
import csv
import io
import secrets
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Header, UploadFile, File, Form
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func, or_, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .security import db_session, current_user, admin, verify_password, token_for, hash_password
from .models import User, Community, Patient, Event, Task, Record, RecordTask, Job, Transcript, Audit, now
from .storage import LocalStorage
from .models import PatientCommunity, TaskDoctor
from .progress import counts, progress, summarize, task_rows, eligible, visits, matches, TARGET
from .participants import validate_tasks
from .participants import link_tasks, rosters, matching_participant, can_read, first_task_id

app = FastAPI(title="社区随访录音与转录系统", version="1.0")
from .recordings import router as recording_router
app.include_router(recording_router)
from .remote_asr import router as remote_router
app.include_router(remote_router)
from .archive import router as archive_router
app.include_router(archive_router)

def audit(db, user, action, target=None):
    db.add(Audit(user_id=user.id if user else None, action=action, target_id=target))

def allowed(db, user, record):
    if record.deleted_at or record.kind != "patient":
        raise HTTPException(404, "随访记录不存在")
    if user.role != "admin" and not db.scalar(select(Record.id).where(Record.id == record.id, can_read(user))):
        raise HTTPException(403, "无权访问此记录")

def single_upload_task(db, user, record):
    allowed(db, user, record)
    ids = db.scalars(select(RecordTask.task_id).where(RecordTask.record_id == record.id).limit(2)).all()
    if record.device_id or record.draft_state != "finalized" or len(ids) != 1:
        raise HTTPException(409, "请通过分片录音流程提交")
    return db.get(Task, ids[0])

def task_data(db, task, staff_id):
    p = db.get(Patient, task.patient_id)
    doctor = db.get(User, staff_id)
    n = dict(db.execute(counts([p.id])).all()).get(p.id, 0)
    return dict(event_id=task.event_id, event_name=db.get(Event, task.event_id).name,
                community_id=task.community_id, community_name=db.get(Community, task.community_id).name,
                patient_id=p.id, patient_code=p.patient_code, patient_name=p.name, sex=p.sex, age=p.age,
                assigned_user_id=staff_id, is_shared=task.is_shared, doctor_name=doctor.display_name, **progress(n))

def record_data(db, record):
    roster = rosters(db, [record.id])[record.id]
    if not roster["task_ids"]:
        raise HTTPException(409, "随访记录缺少患者任务")
    task = db.get(Task, roster["task_ids"][0])
    job = db.scalar(select(Job).where(Job.record_id == record.id).order_by(Job.created_at.desc()))
    data = task_data(db, task, record.staff_id)
    data.update(roster)
    data.update({"id": record.id, "task_id": task.id, "staff_id": record.staff_id, "created_at": record.created_at, "completed_at": record.completed_at, "upload_status": record.upload_status, "duration_seconds": record.duration_seconds, "note": record.note, "audio_sha256": record.audio_sha256, "audio_bytes": record.audio_bytes, "transcription_status": job.status if job else "not_started", "transcription_error": job.last_error if job else None})
    return data

class Login(BaseModel):
    username: str
    password: str

class CreateRecord(BaseModel):
    task_id: str
    consent_confirmed: bool

class Finalize(BaseModel):
    duration_seconds: int = Field(ge=0, le=86400)
    note: str = Field(default="", max_length=4000)

class NewEvent(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    starts_at: datetime | None = None
    ends_at: datetime | None = None

class NewStaff(BaseModel):
    community_id: str
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=80)
    password: str | None = Field(default=None, min_length=12, max_length=128)

class NewPatient(BaseModel):
    community_id: str
    patient_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    sex: str | None = None
    age: int | None = Field(default=None, ge=0, le=130)

@app.get("/api/v1/health")
def health(): return {"status": "ok"}

@app.post("/api/v1/auth/login")
def login(body: Login, db: Session = Depends(db_session)):
    user = db.scalar(select(User).where(User.username == body.username))
    if not user or user.role != "admin" or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "账号或密码错误")
    audit(db, user, "login")
    db.commit()
    return {"access_token": token_for(user), "token_type": "bearer"}

@app.get("/api/v1/staff/directory")
def staff_directory(db: Session = Depends(db_session)):
    communities = db.scalars(select(Community).order_by(Community.code)).all()
    staff = db.scalars(select(User).where(User.role == "staff").order_by(User.display_name, User.username)).all()
    return {"communities": [{"id": c.id, "name": c.name} for c in communities],
            "doctors": [{"id": u.id, "community_id": u.community_id, "name": u.display_name, "username": u.username} for u in staff]}

@app.post("/api/v1/staff/select/{user_id}")
def select_staff(user_id: str, db: Session = Depends(db_session)):
    user = db.get(User, user_id)
    if not user or user.role != "staff": raise HTTPException(404, "医护人员不存在")
    return {"access_token": token_for(user), "token_type": "bearer"}

@app.get("/api/v1/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "username": user.username, "display_name": user.display_name, "role": user.role, "community_id": user.community_id}

@app.get("/api/v1/events")
def events(db: Session = Depends(db_session), user: User = Depends(current_user)):
    return [{"id": e.id, "name": e.name, "starts_at": e.starts_at, "ends_at": e.ends_at} for e in db.scalars(select(Event).order_by(Event.starts_at.desc())).all()]

@app.post("/api/v1/events")
def create_event(body: NewEvent, db: Session = Depends(db_session), user: User = Depends(admin)):
    name = body.name.strip()
    if len(name) < 2: raise HTTPException(422, "活动名称至少 2 个字符")
    if body.starts_at and body.ends_at and body.ends_at <= body.starts_at:
        raise HTTPException(422, "结束时间必须晚于开始时间")
    if db.scalar(select(Event).where(Event.name == name)):
        raise HTTPException(409, "活动名称已存在")
    event = Event(name=name, starts_at=body.starts_at, ends_at=body.ends_at)
    db.add(event); db.flush(); audit(db, user, "create_event", event.id); db.commit()
    return {"id": event.id, "name": event.name, "starts_at": event.starts_at, "ends_at": event.ends_at}

@app.get("/api/v1/communities")
def communities(db: Session = Depends(db_session), user: User = Depends(current_user)):
    q = select(Community).order_by(Community.code)
    if user.role != "admin": q = q.where(Community.id == user.community_id)
    return [{"id": c.id, "code": c.code, "name": c.name} for c in db.scalars(q).all()]

@app.get("/api/v1/users")
def users(community_id: str | None = None, db: Session = Depends(db_session), user: User = Depends(admin)):
    q = select(User).where(User.role == "staff").order_by(User.username)
    if community_id: q = q.where(User.community_id == community_id)
    return [{"id": u.id, "username": u.username, "display_name": u.display_name, "community_id": u.community_id} for u in db.scalars(q).all()]

@app.post("/api/v1/users")
def create_staff(body: NewStaff, db: Session = Depends(db_session), user: User = Depends(admin)):
    if not db.get(Community, body.community_id): raise HTTPException(404, "社区不存在")
    if not body.display_name.strip(): raise HTTPException(422, "医护姓名不能为空")
    if db.scalar(select(User).where(User.username == body.username)): raise HTTPException(409, "账号已存在")
    staff = User(community_id=body.community_id, username=body.username, display_name=body.display_name.strip(), role="staff", password_hash=hash_password(body.password or secrets.token_urlsafe(32)))
    db.add(staff)
    try:
        db.flush(); audit(db, user, "create_staff", staff.id); db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "账号已存在")
    return {"id": staff.id, "username": staff.username, "display_name": staff.display_name, "community_id": staff.community_id}

@app.get("/api/v1/patients")
def patients(community_id: str | None = None, search: str = "", limit: int = 100, db: Session = Depends(db_session), user: User = Depends(current_user)):
    q = select(Patient, PatientCommunity.community_id).join(PatientCommunity)
    if user.role != "admin":
        q = q.where(PatientCommunity.community_id == user.community_id,
                    Patient.id.in_(select(Task.patient_id).where(eligible(user.id, user.community_id))))
    elif community_id:
        q = q.where(PatientCommunity.community_id == community_id)
    if search:
        q = q.where(Patient.name.contains(search) | Patient.patient_code.contains(search))
    return [dict(id=p.id, community_id=cid, patient_code=p.patient_code, name=p.name, sex=p.sex, age=p.age)
            for p,cid in db.execute(q.limit(min(limit, 500)))]

@app.post("/api/v1/patients")
def create_patient(body: NewPatient, db: Session = Depends(db_session), user: User = Depends(admin)):
    if not db.get(Community, body.community_id): raise HTTPException(404, "社区不存在")
    if not body.patient_code.strip() or not body.name.strip(): raise HTTPException(422, "患者编号和姓名不能为空")
    code = body.patient_code.strip()
    patient = db.scalar(select(Patient).where(Patient.patient_code == code))
    try:
        if patient is None:
            patient = Patient(patient_code=code, name=body.name.strip(), sex=body.sex, age=body.age)
            db.add(patient)
            db.flush()
        elif patient.name.strip() != body.name.strip() or (body.sex and patient.sex and patient.sex != body.sex):
            raise HTTPException(409, "全局编号对应的患者姓名或性别不一致")
        db.add(PatientCommunity(patient_id=patient.id, community_id=body.community_id))
        db.flush()
        audit(db, user, "create_patient", patient.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "此站点已存在该患者或编号冲突")
    return dict(id=patient.id, community_id=body.community_id, patient_code=code, name=patient.name)

@app.get("/api/v1/tasks")
def tasks(event_id: str | None = None, community_id: str | None = None, assigned_user_id: str | None = None, status: str | None = None, db: Session = Depends(db_session), user: User = Depends(current_user)):
    return task_rows(db, user, event_id, community_id, assigned_user_id, status)

@app.post("/api/v1/tasks/import")
async def import_tasks(event_id: str = Form(...), file: UploadFile = File(...), db: Session = Depends(db_session), user: User = Depends(admin)):
    if not db.get(Event, event_id): raise HTTPException(404, "活动不存在")
    raw = await file.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024: raise HTTPException(413, "CSV 超过 1 MB")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        required = {"community_code", "patient_code", "patient_name", "doctor_username"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise HTTPException(422, "CSV 必须包含 community_code, patient_code, patient_name, doctor_username")
        rows = list(reader)
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV 必须使用 UTF-8 编码")
    if not rows or len(rows) > 1000: raise HTTPException(422, "CSV 必须包含 1 至 1000 行")
    communities_by_code = {c.code: c for c in db.scalars(select(Community)).all()}
    doctors_by_name = {u.username: u for u in db.scalars(select(User).where(User.role == "staff")).all()}
    registry = {p.patient_code: p for p in db.scalars(select(Patient))}
    memberships = set(db.execute(select(PatientCommunity.patient_id, PatientCommunity.community_id)).all())
    existing = {(t.community_id, t.patient_id): t for t in db.scalars(select(Task).where(Task.event_id == event_id))}
    assignments = set(db.execute(select(TaskDoctor.task_id, TaskDoctor.user_id)).all())
    created_patients = created_tasks = skipped_tasks = new_assignments = 0
    for line, row in enumerate(rows, start=2):
        code = (row.get("community_code") or "").strip()
        patient_code = (row.get("patient_code") or "").strip()
        patient_name = (row.get("patient_name") or "").strip()
        username = (row.get("doctor_username") or "").strip()
        if not code or not patient_code or not patient_name or not username:
            raise HTTPException(422, f"第 {line} 行缺少必填字段")
        community = communities_by_code.get(code)
        doctor = doctors_by_name.get(username)
        if not community or not doctor or doctor.community_id != community.id:
            raise HTTPException(422, f"第 {line} 行社区或医生无效")
        patient = registry.get(patient_code)
        sex = (row.get("sex") or "").strip() or None
        age_raw = (row.get("age") or "").strip()
        if sex and sex not in ("男", "女", "其他"): raise HTTPException(422, f"第 {line} 行性别无效")
        if age_raw and (not age_raw.isdigit() or int(age_raw) > 130): raise HTTPException(422, f"第 {line} 行年龄无效")
        if patient and (patient.name.strip() != patient_name or (sex and patient.sex and patient.sex != sex)):
            raise HTTPException(422, f"第 {line} 行患者编号与全局姓名或性别不一致")
        if not patient:
            patient = Patient(patient_code=patient_code, name=patient_name, sex=sex, age=int(age_raw) if age_raw else None)
            db.add(patient)
            db.flush()
            registry[patient_code] = patient
            created_patients += 1
        elif sex and not patient.sex:
            patient.sex = sex
        if (patient.id, community.id) not in memberships:
            db.add(PatientCommunity(patient_id=patient.id, community_id=community.id))
            db.flush()
            memberships.add((patient.id, community.id))
        key = (community.id, patient.id)
        task = existing.get(key)
        if not task:
            task = Task(event_id=event_id, patient_id=patient.id, community_id=community.id)
            db.add(task)
            db.flush()
            existing[key] = task
            created_tasks += 1
        if task.is_shared or (task.id, doctor.id) in assignments:
            skipped_tasks += 1
        else:
            db.add(TaskDoctor(task_id=task.id, user_id=doctor.id))
            assignments.add((task.id, doctor.id))
            new_assignments += 1
    try:
        db.flush(); audit(db, user, "import_tasks", event_id); db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "导入期间发生编号冲突，请刷新后重试")
    return {"new_assignments": new_assignments, "created_patients": created_patients, "created_tasks": created_tasks, "skipped_tasks": skipped_tasks}

@app.get("/api/v1/dashboard/summary")
def summary(event_id: str | None = None, community_id: str | None = None, db: Session = Depends(db_session), user: User = Depends(current_user)):
    rows = tasks(event_id, community_id, None, None, db, user)
    return summarize(rows)

@app.get("/api/v1/dashboard/visits")
def visit_history(db: Session = Depends(db_session), user: User = Depends(admin)):
    pairs = visits().subquery()
    q = (select(pairs.c.pid, Record, User.display_name, Community.name, Task.community_id, Task.event_id, pairs.c.tid)
         .select_from(pairs).join(Record, Record.id == pairs.c.rid)
         .join(Task, Task.id == pairs.c.tid).join(Community, Community.id == Task.community_id)
         .join(User, User.id == Record.staff_id).order_by(Record.completed_at, Record.id))
    return [dict(patient_id=pid, task_id=tid, id=r.id, staff_id=r.staff_id, doctor_name=name,
                 community_id=cid, community_name=site, event_id=eid, completed_at=r.completed_at,
                 duration_seconds=r.duration_seconds or 0) for pid,r,name,site,cid,eid,tid in db.execute(q)]

@app.post("/api/v1/followups")
def create_followup(body: CreateRecord, idempotency_key: str | None = Header(default=None), db: Session = Depends(db_session), user: User = Depends(current_user)):
    if not body.consent_confirmed: raise HTTPException(422, "必须确认录音授权")
    task = db.get(Task, body.task_id)
    if not task: raise HTTPException(404, "任务不存在")
    if idempotency_key:
        old = db.scalar(select(Record).where(Record.idempotency_key == idempotency_key))
        if old and old.deleted_at: raise HTTPException(409, "记录已删除")
        if old:
            if old.staff_id != user.id or rosters(db, [old.id])[old.id]["task_ids"] != [task.id]: raise HTTPException(409, "幂等键已用于其他记录")
            return record_data(db, old)
    validate_tasks(db, [task.id], user)
    record = Record(community_id=task.community_id, staff_id=user.id, created_by=user.id, consent_recorded_at=now(), idempotency_key=idempotency_key)
    db.add(record); db.flush(); link_tasks(db, record, [task.id]); audit(db, user, "create_followup", record.id); db.commit()
    return record_data(db, record)

@app.post("/api/v1/followups/{record_id}/audio")
async def upload_audio(record_id: str, file: UploadFile = File(...), x_content_sha256: str = Header(...), db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = db.get(Record, record_id)
    if not record: raise HTTPException(404, "记录不存在")
    task = single_upload_task(db, user, record)
    if not record.completed_at: validate_tasks(db, [task.id], user)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", x_content_sha256): raise HTTPException(422, "SHA-256 格式错误")
    if record.upload_status == "uploaded":
        if record.audio_sha256 == x_content_sha256.lower(): return record_data(db, record)
        raise HTTPException(409, "已有不同音频，不可覆盖")
    mime = (file.content_type or "").split(";", 1)[0].strip().lower()
    if mime not in ("audio/webm", "video/webm", "audio/ogg", "audio/mp4", "audio/wav", "audio/mpeg"):
        raise HTTPException(415, "不支持的音频格式")
    storage = LocalStorage()
    key, size = await storage.save(file, record.id, x_content_sha256, mime, record.created_at)
    record.audio_key = key; record.audio_sha256 = x_content_sha256.lower(); record.audio_bytes = size; record.audio_mime = mime; record.upload_status = "uploaded"
    audit(db, user, "upload_audio", record.id); db.commit()
    return record_data(db, record)

@app.post("/api/v1/followups/{record_id}/finalize")
def finalize(record_id: str, body: Finalize, db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = db.scalar(select(Record).where(Record.id == record_id)
                       .with_for_update().execution_options(populate_existing=True))
    if not record: raise HTTPException(404, "记录不存在")
    task = single_upload_task(db, user, record)
    if record.upload_status != "uploaded": raise HTTPException(409, "录音尚未上传")
    if record.completed_at: return record_data(db, record)
    validate_tasks(db, [task.id], user, lock=True)
    record.archived_at = record.completed_at = now(); record.duration_seconds = body.duration_seconds; record.note = body.note
    db.add(Job(record_id=record.id, status="queued")); audit(db, user, "finalize", record.id); db.commit()
    return record_data(db, record)

@app.get("/api/v1/followups")
def followups(event_id: str | None = None, community_id: str | None = None, status: str | None = None, search: str = "", page: int = 1, page_size: int = 50, db: Session = Depends(db_session), user: User = Depends(current_user)):
    q = select(Record, Task, Patient, Community, Event, User).where(Record.deleted_at.is_(None)).select_from(Record).join(Task, Task.id == first_task_id()).join(Patient, Task.patient_id == Patient.id).join(Community, Task.community_id == Community.id).join(Event, Task.event_id == Event.id).outerjoin(User, Record.staff_id == User.id)
    if user.role != "admin":
        q = q.where(can_read(user))
    elif community_id: q = q.where(Task.community_id == community_id)
    if event_id: q = q.where(Task.event_id == event_id)
    if status: q = q.where(Record.upload_status == status)
    if search: q = q.where(matching_participant(Patient.name.icontains(search, autoescape=True) | Patient.patient_code.icontains(search, autoescape=True)))
    count = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.execute(q.order_by(Record.completed_at.desc().nullslast(), Record.id).offset((max(page,1)-1)*min(page_size,100)).limit(min(page_size,100))).all()
    ids = [r.id for r, *_ in rows]
    members = rosters(db, ids)
    jobs = {}
    if ids:
        for job in db.scalars(select(Job).where(Job.record_id.in_(ids)).order_by(Job.created_at)):
            jobs[job.record_id] = job
    items = []
    for r, t, p, c, e, doctor in rows:
        job = jobs.get(r.id)
        items.append({**members[r.id], "id": r.id, "task_id": t.id, "event_id": e.id, "event_name": e.name, "community_id": c.id, "community_name": c.name, "patient_id": p.id, "patient_code": p.patient_code, "patient_name": p.name, "sex": p.sex, "age": p.age, "assigned_user_id": r.staff_id, "doctor_name": doctor.display_name if doctor else "未分配", "staff_id": r.staff_id, "created_at": r.created_at, "completed_at": r.completed_at, "upload_status": r.upload_status, "duration_seconds": r.duration_seconds, "note": r.note, "audio_sha256": r.audio_sha256, "audio_bytes": r.audio_bytes, "transcription_status": job.status if job else "not_started", "transcription_error": job.last_error if job else None})
    return {"total": count, "items": items}

@app.get("/api/v1/followups/export")
def export_followups(event_id: str | None = None, community_id: str | None = None, assigned_user_id: str | None = None, status: str | None = None, search: str = "", db: Session = Depends(db_session), user: User = Depends(admin)):
    def csv_safe(value):
        text = str(value if value is not None else "")
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
    latest = select(Transcript.record_id, func.max(Transcript.version).label("version")).group_by(Transcript.record_id).subquery()
    q = select(Record, Task, Patient, Community, Event, User, Transcript).select_from(Record).join(Task, Task.id == first_task_id()).join(Patient, Task.patient_id == Patient.id).join(Community, Task.community_id == Community.id).join(Event, Task.event_id == Event.id).outerjoin(User, Record.staff_id == User.id).outerjoin(latest, latest.c.record_id == Record.id).outerjoin(Transcript, (Transcript.record_id == latest.c.record_id) & (Transcript.version == func.coalesce(Record.selected_version, latest.c.version)) & (Transcript.version > Record.audio_floor)).where(Record.deleted_at.is_(None))
    if event_id: q = q.where(Event.id == event_id)
    if community_id: q = q.where(Community.id == community_id)
    filters = []
    if assigned_user_id: q = q.where(Record.staff_id == assigned_user_id)
    if status:
        totals = dict(db.execute(counts()).all())
        ids = [pid for pid in db.scalars(select(Patient.id)) if matches(min(totals.get(pid,0),TARGET), status)]
        filters.append(Task.patient_id.in_(ids))
    if search:
        filters.append(or_(*(field.icontains(search, autoescape=True) for field in
                             (Patient.name, Patient.patient_code, Community.name, User.display_name))))
    q = q.where(matching_participant(*filters))
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["记录编号", "活动", "社区", "医生", "随访类型", "患者人数", "患者编号", "患者姓名", "完成时间", "录音时长(秒)", "上传状态", "转录状态", "转录全文", "备注"])
    jobs = {}
    for job in db.scalars(select(Job).order_by(Job.created_at)):
        jobs[job.record_id] = job
    rows = db.execute(q.order_by(Record.completed_at.desc().nullslast(), Record.id)).all()
    members = rosters(db, [row[0].id for row in rows])
    for record, task, patient, community, event, doctor, transcript in rows:
        patients = members[record.id]["patients"]
        names = "、".join(p["patient_name"] for p in patients)
        codes = "、".join(p["patient_code"] for p in patients)
        job = jobs.get(record.id)
        writer.writerow([csv_safe(value) for value in [record.id, event.name, community.name, doctor.display_name if doctor else "", "多人随访" if len(patients)>1 else "单人随访", len(patients), codes, names, record.completed_at.isoformat() if record.completed_at else "", record.duration_seconds or "", record.upload_status, job.status if job else "not_started", transcript.full_text if transcript else "", record.note or ""]])
    audit(db, user, "export_followups"); db.commit()
    return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=followups.csv"})

@app.get("/api/v1/followups/{record_id}")
def followup(record_id: str, db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = db.get(Record, record_id)
    if not record: raise HTTPException(404, "记录不存在")
    allowed(db, user, record)
    return record_data(db, record)

@app.get("/api/v1/followups/{record_id}/audio")
def audio(record_id: str, db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = db.get(Record, record_id)
    if not record: raise HTTPException(404, "记录不存在")
    allowed(db, user, record)
    if not record.audio_key: raise HTTPException(404, "录音不存在")
    path = LocalStorage().path(record.audio_key)
    if not path.is_file(): raise HTTPException(404, "录音文件缺失")
    audit(db, user, "play_audio", record.id); db.commit()
    return FileResponse(path, media_type=record.audio_mime or "audio/webm")

@app.get("/api/v1/followups/{record_id}/transcript")
def transcript(record_id: str, db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = db.get(Record, record_id)
    if not record: raise HTTPException(404, "记录不存在")
    allowed(db, user, record)
    rows = db.scalars(select(Transcript).where(Transcript.record_id == record_id, Transcript.version > record.audio_floor).order_by((Transcript.version == record.selected_version).desc(), Transcript.version.desc())).all()
    return [{"version": t.version, "full_text": t.full_text, "segments": t.segments, "model_version": t.model_version, "language": t.language, "created_at": t.created_at} for t in rows]

@app.post("/api/v1/followups/{record_id}/retry-transcription")
def retry_transcription(record_id: str, db: Session = Depends(db_session), user: User = Depends(admin)):
    record = db.get(Record, record_id, with_for_update=True)
    if not record or record.deleted_at or not record.completed_at: raise HTTPException(404, "已提交记录不存在")
    active = db.scalar(select(Job).where(Job.record_id == record_id, Job.status.in_(["queued", "processing", "retry_wait"])))
    if active: raise HTTPException(409, "转录任务正在进行")
    db.add(Job(record_id=record_id, status="queued")); audit(db, user, "retry_transcription", record_id); db.commit()
    return {"status": "queued"}
