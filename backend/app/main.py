import re
import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Header, UploadFile, File
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .security import db_session, current_user, admin, verify_password, token_for
from .models import User, Community, Patient, Event, Task, Record, Job, Transcript, Audit, now
from .storage import LocalStorage

app = FastAPI(title="社区随访录音与转录系统", version="1.0")

def audit(db, user, action, target=None):
    db.add(Audit(user_id=user.id if user else None, action=action, target_id=target))

def allowed(db, user, record):
    task = db.get(Task, record.task_id)
    patient = db.get(Patient, task.patient_id)
    if user.role != "admin" and (patient.community_id != user.community_id or task.assigned_user_id != user.id):
        raise HTTPException(403, "无权访问此记录")
    return task, patient

def task_data(db, task):
    patient = db.get(Patient, task.patient_id)
    community = db.get(Community, patient.community_id)
    event = db.get(Event, task.event_id)
    user = db.get(User, task.assigned_user_id) if task.assigned_user_id else None
    return {"id": task.id, "event_id": event.id, "event_name": event.name, "community_id": community.id, "community_name": community.name, "patient_id": patient.id, "patient_code": patient.patient_code, "patient_name": patient.name, "sex": patient.sex, "age": patient.age, "assigned_user_id": task.assigned_user_id, "doctor_name": user.display_name if user else "未分配", "status": task.status, "effective_record_id": task.effective_record_id}

def record_data(db, record):
    task = db.get(Task, record.task_id)
    job = db.scalar(select(Job).where(Job.record_id == record.id).order_by(Job.created_at.desc()))
    data = task_data(db, task)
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

@app.get("/api/v1/health")
def health(): return {"status": "ok"}

@app.post("/api/v1/auth/login")
def login(body: Login, db: Session = Depends(db_session)):
    user = db.scalar(select(User).where(User.username == body.username))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "账号或密码错误")
    audit(db, user, "login")
    db.commit()
    return {"access_token": token_for(user), "token_type": "bearer"}

@app.get("/api/v1/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "username": user.username, "display_name": user.display_name, "role": user.role, "community_id": user.community_id}

@app.get("/api/v1/events")
def events(db: Session = Depends(db_session), user: User = Depends(current_user)):
    return [{"id": e.id, "name": e.name, "starts_at": e.starts_at, "ends_at": e.ends_at} for e in db.scalars(select(Event).order_by(Event.starts_at.desc())).all()]

@app.get("/api/v1/communities")
def communities(db: Session = Depends(db_session), user: User = Depends(current_user)):
    q = select(Community).order_by(Community.code)
    if user.role != "admin": q = q.where(Community.id == user.community_id)
    return [{"id": c.id, "code": c.code, "name": c.name} for c in db.scalars(q).all()]

@app.get("/api/v1/patients")
def patients(community_id: str | None = None, search: str = "", limit: int = 100, db: Session = Depends(db_session), user: User = Depends(current_user)):
    q = select(Patient)
    if user.role != "admin": q = q.where(Patient.community_id == user.community_id)
    elif community_id: q = q.where(Patient.community_id == community_id)
    if search: q = q.where((Patient.name.contains(search)) | (Patient.patient_code.contains(search)))
    return [{"id": p.id, "community_id": p.community_id, "patient_code": p.patient_code, "name": p.name, "sex": p.sex, "age": p.age} for p in db.scalars(q.limit(min(limit, 500))).all()]

@app.get("/api/v1/tasks")
def tasks(event_id: str | None = None, community_id: str | None = None, assigned_user_id: str | None = None, status: str | None = None, db: Session = Depends(db_session), user: User = Depends(current_user)):
    q = select(Task, Patient, Community, Event, User).join(Patient, Patient.id == Task.patient_id).join(Community, Community.id == Patient.community_id).join(Event, Event.id == Task.event_id).outerjoin(User, User.id == Task.assigned_user_id)
    if user.role != "admin": q = q.where(Patient.community_id == user.community_id, Task.assigned_user_id == user.id)
    else:
        if community_id: q = q.where(Patient.community_id == community_id)
        if assigned_user_id: q = q.where(Task.assigned_user_id == assigned_user_id)
    if event_id: q = q.where(Task.event_id == event_id)
    if status: q = q.where(Task.status == status)
    return [{"id": t.id, "event_id": e.id, "event_name": e.name, "community_id": c.id, "community_name": c.name, "patient_id": p.id, "patient_code": p.patient_code, "patient_name": p.name, "sex": p.sex, "age": p.age, "assigned_user_id": t.assigned_user_id, "doctor_name": doctor.display_name if doctor else "未分配", "status": t.status, "effective_record_id": t.effective_record_id} for t, p, c, e, doctor in db.execute(q.order_by(Patient.patient_code).limit(50000)).all()]

@app.get("/api/v1/dashboard/summary")
def summary(event_id: str | None = None, community_id: str | None = None, db: Session = Depends(db_session), user: User = Depends(current_user)):
    rows = tasks(event_id, community_id, None, None, db, user)
    return {"total": len(rows), "completed": sum(r["status"] == "completed" for r in rows), "pending": sum(r["status"] != "completed" for r in rows)}

@app.post("/api/v1/followups")
def create_followup(body: CreateRecord, idempotency_key: str | None = Header(default=None), db: Session = Depends(db_session), user: User = Depends(current_user)):
    if not body.consent_confirmed: raise HTTPException(422, "必须确认录音授权")
    task = db.get(Task, body.task_id)
    if not task: raise HTTPException(404, "任务不存在")
    patient = db.get(Patient, task.patient_id)
    if user.role != "admin" and (patient.community_id != user.community_id or task.assigned_user_id != user.id): raise HTTPException(403, "无权创建此记录")
    if idempotency_key:
        old = db.scalar(select(Record).where(Record.idempotency_key == idempotency_key))
        if old:
            if old.task_id != task.id or old.staff_id != user.id: raise HTTPException(409, "幂等键已用于其他记录")
            return record_data(db, old)
    record = Record(task_id=task.id, staff_id=user.id, created_by=user.id, consent_recorded_at=now(), idempotency_key=idempotency_key)
    db.add(record); db.flush(); audit(db, user, "create_followup", record.id); db.commit()
    return record_data(db, record)

@app.post("/api/v1/followups/{record_id}/audio")
async def upload_audio(record_id: str, file: UploadFile = File(...), x_content_sha256: str = Header(...), db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = db.get(Record, record_id)
    if not record: raise HTTPException(404, "记录不存在")
    allowed(db, user, record)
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
    record = db.get(Record, record_id)
    if not record: raise HTTPException(404, "记录不存在")
    task, _ = allowed(db, user, record)
    if record.upload_status != "uploaded": raise HTTPException(409, "录音尚未上传")
    if record.completed_at: return record_data(db, record)
    record.completed_at = now(); record.duration_seconds = body.duration_seconds; record.note = body.note
    task.status = "completed"; task.effective_record_id = record.id
    db.add(Job(record_id=record.id, status="queued")); audit(db, user, "finalize", record.id); db.commit()
    return record_data(db, record)

@app.get("/api/v1/followups")
def followups(event_id: str | None = None, community_id: str | None = None, status: str | None = None, search: str = "", page: int = 1, page_size: int = 50, db: Session = Depends(db_session), user: User = Depends(current_user)):
    q = select(Record, Task, Patient, Community, Event, User).join(Task, Record.task_id == Task.id).join(Patient, Task.patient_id == Patient.id).join(Community, Patient.community_id == Community.id).join(Event, Task.event_id == Event.id).outerjoin(User, Task.assigned_user_id == User.id)
    if user.role != "admin": q = q.where(Patient.community_id == user.community_id, Task.assigned_user_id == user.id)
    elif community_id: q = q.where(Patient.community_id == community_id)
    if event_id: q = q.where(Task.event_id == event_id)
    if status: q = q.where(Record.upload_status == status)
    if search: q = q.where((Patient.name.contains(search)) | (Patient.patient_code.contains(search)))
    count = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.execute(q.order_by(Record.created_at.desc()).offset((max(page,1)-1)*min(page_size,100)).limit(min(page_size,100))).all()
    ids = [r.id for r, *_ in rows]
    jobs = {}
    if ids:
        for job in db.scalars(select(Job).where(Job.record_id.in_(ids)).order_by(Job.created_at)):
            jobs[job.record_id] = job
    items = []
    for r, t, p, c, e, doctor in rows:
        job = jobs.get(r.id)
        items.append({"id": r.id, "task_id": t.id, "event_id": e.id, "event_name": e.name, "community_id": c.id, "community_name": c.name, "patient_id": p.id, "patient_code": p.patient_code, "patient_name": p.name, "sex": p.sex, "age": p.age, "assigned_user_id": t.assigned_user_id, "doctor_name": doctor.display_name if doctor else "未分配", "staff_id": r.staff_id, "created_at": r.created_at, "completed_at": r.completed_at, "upload_status": r.upload_status, "duration_seconds": r.duration_seconds, "note": r.note, "audio_sha256": r.audio_sha256, "audio_bytes": r.audio_bytes, "transcription_status": job.status if job else "not_started", "transcription_error": job.last_error if job else None})
    return {"total": count, "items": items}

@app.get("/api/v1/followups/export")
def export_followups(event_id: str | None = None, community_id: str | None = None, assigned_user_id: str | None = None, status: str | None = None, search: str = "", db: Session = Depends(db_session), user: User = Depends(admin)):
    def csv_safe(value):
        text = str(value if value is not None else "")
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
    latest = select(Transcript.record_id, func.max(Transcript.version).label("version")).group_by(Transcript.record_id).subquery()
    q = select(Record, Task, Patient, Community, Event, User, Transcript).join(Task, Record.task_id == Task.id).join(Patient, Task.patient_id == Patient.id).join(Community, Patient.community_id == Community.id).join(Event, Task.event_id == Event.id).outerjoin(User, Task.assigned_user_id == User.id).outerjoin(latest, latest.c.record_id == Record.id).outerjoin(Transcript, (Transcript.record_id == latest.c.record_id) & (Transcript.version == latest.c.version))
    if event_id: q = q.where(Event.id == event_id)
    if community_id: q = q.where(Community.id == community_id)
    if assigned_user_id: q = q.where(Task.assigned_user_id == assigned_user_id)
    if status: q = q.where(Task.status == status)
    if search: q = q.where((Patient.name.contains(search)) | (Patient.patient_code.contains(search)) | (Community.name.contains(search)) | (User.display_name.contains(search)))
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["记录编号", "活动", "社区", "医生", "患者编号", "患者", "完成时间", "录音时长(秒)", "上传状态", "转录状态", "转录全文", "备注"])
    jobs = {}
    for job in db.scalars(select(Job).order_by(Job.created_at)):
        jobs[job.record_id] = job
    for record, task, patient, community, event, doctor, transcript in db.execute(q.order_by(Record.created_at.desc())):
        job = jobs.get(record.id)
        writer.writerow([csv_safe(value) for value in [record.id, event.name, community.name, doctor.display_name if doctor else "", patient.patient_code, patient.name, record.completed_at.isoformat() if record.completed_at else "", record.duration_seconds or "", record.upload_status, job.status if job else "not_started", transcript.full_text if transcript else "", record.note or ""]])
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
    rows = db.scalars(select(Transcript).where(Transcript.record_id == record_id).order_by(Transcript.version.desc())).all()
    return [{"version": t.version, "full_text": t.full_text, "segments": t.segments, "model_version": t.model_version, "language": t.language, "created_at": t.created_at} for t in rows]

@app.post("/api/v1/followups/{record_id}/retry-transcription")
def retry_transcription(record_id: str, db: Session = Depends(db_session), user: User = Depends(admin)):
    record = db.get(Record, record_id)
    if not record or not record.completed_at: raise HTTPException(404, "已提交记录不存在")
    active = db.scalar(select(Job).where(Job.record_id == record_id, Job.status.in_(["queued", "processing", "retry_wait"])))
    if active: raise HTTPException(409, "转录任务正在进行")
    db.add(Job(record_id=record_id, status="queued")); audit(db, user, "retry_transcription", record_id); db.commit()
    return {"status": "queued"}
