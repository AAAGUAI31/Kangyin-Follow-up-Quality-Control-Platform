"""Remote transcription leases. No patient metadata is sent to workers."""
import os
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .models import Job, Record, Transcript, now
from .security import admin, db_session
from .storage import LocalStorage

router = APIRouter(prefix="/api/v1")
LEASE = timedelta(minutes=5)


def authenticate(authorization: str = Header(default="")):
    token = os.getenv("REMOTE_ASR_TOKEN", "")
    if len(token) < 32 or not secrets.compare_digest(
        authorization.encode(), ("Bearer " + token).encode()
    ):
        raise HTTPException(401, "Worker authentication required")


worker = APIRouter(prefix="/worker", dependencies=[Depends(authenticate)])


@worker.post("/claim")
def claim(db: Session = Depends(db_session)):
    at = now()
    job = db.scalar(select(Job).where(or_(
        Job.status.in_(["queued", "retry_wait"]) & (Job.available_at <= at),
        (Job.status == "processing") & (Job.lease_until <= at),
    )).order_by(Job.created_at, Job.id).limit(1).with_for_update(skip_locked=True))
    if not job:
        return None
    record = db.get(Record, job.record_id)
    job.worker_id = secrets.token_hex(24)
    job.status = "processing"
    job.lease_until = at + LEASE
    job.attempts += 1
    db.commit()
    return {"id": job.id, "lease": job.worker_id, "sha256": record.audio_sha256}


def held(job_id: str, x_lease: str = Header(), db: Session = Depends(db_session)):
    rid = db.scalar(select(Job.record_id).where(Job.id == job_id))
    if rid:
        db.get(Record, rid, with_for_update=True)
    job = db.scalar(select(Job).where(
        Job.id == job_id, Job.worker_id == x_lease,
        Job.status == "processing", Job.lease_until > now()
    ).with_for_update())
    if not job:
        raise HTTPException(409, "Lease expired")
    return job


@worker.get("/{job_id}/audio")
def audio(job: Job = Depends(held), db: Session = Depends(db_session)):
    path = LocalStorage().path(db.get(Record, job.record_id).audio_key)
    db.commit()
    return FileResponse(path, headers={"Cache-Control": "no-store"})


@worker.post("/{job_id}/heartbeat")
def heartbeat(job: Job = Depends(held), db: Session = Depends(db_session)):
    job.lease_until = now() + LEASE
    db.commit()


class Result(BaseModel):
    full_text: str
    segments: list[dict]
    model: str = Field(max_length=120)
    language: str = Field(default="zh", max_length=16)


@worker.post("/{job_id}/complete")
def complete(body: Result, job: Job = Depends(held), db: Session = Depends(db_session)):
    db.get(Record, job.record_id, with_for_update=True)
    version = db.scalar(select(func.max(Transcript.version)).where(
        Transcript.record_id == job.record_id)) or 0
    db.add(Transcript(record_id=job.record_id, version=version + 1,
                      full_text=body.full_text, segments=body.segments,
                      model_version=body.model, language=body.language))
    job.status = "completed"
    job.worker_id = job.lease_until = job.last_error = None
    db.commit()


@worker.post("/{job_id}/fail")
def fail(job: Job = Depends(held), db: Session = Depends(db_session)):
    job.status = "retry_wait"
    job.available_at = now() + timedelta(minutes=min(job.attempts, 30))
    job.worker_id = job.lease_until = None
    job.last_error = "远程转录暂未成功，等待自动重试"
    db.commit()


router.include_router(worker)


@router.get("/dashboard/asr", dependencies=[Depends(admin)])
def overview(db: Session = Depends(db_session)):
    at = now()
    latest = select(Job.id, func.row_number().over(
        partition_by=Job.record_id, order_by=(Job.created_at.desc(), Job.id.desc())
    ).label("rn")).subquery()
    counts = {}
    overdue = []
    for job, kind in db.execute(select(Job, Record.kind).join(
        latest, latest.c.id == Job.id).join(Record, Job.record_id == Record.id)
        .where(latest.c.rn == 1, Record.deleted_at.is_(None)).order_by(Job.created_at)):
        counts[job.status] = counts.get(job.status, 0) + 1
        created = job.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=at.tzinfo)
        if job.status != "completed" and at - created > timedelta(hours=24):
            overdue.append({"id": job.record_id, "kind": kind, "since": created})
    return {"counts": counts, "overdue": overdue}
