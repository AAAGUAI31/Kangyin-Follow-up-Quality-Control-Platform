"""Administrator archive corrections. Incoming media is staged outside staff drafts."""
import hashlib
import os
import time
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from .models import Record, RecordTask, AudioChunk, Job, Transcript, User, Audit, Task, now, uid
from .security import admin, db_session
from .participants import link_tasks, rosters
from .progress import eligible
from .recordings import assemble, read_chunk
from .storage import LocalStorage

router = APIRouter(prefix="/api/v1/archive", dependencies=[Depends(admin)])
DB = Depends(db_session)
ADMIN = Depends(admin)
ACTIVE = ("queued", "retry_wait", "processing")


def require(ok, msg, code=422):
    if not ok:
        raise HTTPException(code, msg)


def find(db, rid, rev=None):
    q = select(Record).where(Record.id == rid, Record.draft_state == "finalized",
                             Record.completed_at.is_not(None))
    if rev is not None:
        q = q.with_for_update().execution_options(populate_existing=True)
    r = db.scalar(q)
    require(r, "未找到已归档记录", 404)
    if rev is not None:
        require(r.revision == rev, "记录已变化，请重新打开", 409)
    return r


def snapshot(db, r):
    return dict(id=r.id, revision=r.revision, kind=r.kind, community_id=r.community_id,
                staff_id=r.staff_id, doctor=db.get(User, r.staff_id).display_name,
                group_round=r.group_round, actual=r.completed_at.isoformat(), note=r.note,
                selected=r.selected_version, floor=r.audio_floor, key=r.audio_key, mime=r.audio_mime,
                **rosters(db, [r.id])[r.id])


def log(db, r, user, action, before):
    r.revision = (r.revision or 0) + 1
    r.history = (r.history or []) + [dict(action=action, by=user.display_name,
        at=now().isoformat(), before=before)]
    db.add(Audit(action="archive_" + action, target_id=r.id, user_id=user.id))


def transcripts(db, r):
    return db.scalars(select(Transcript).where(Transcript.record_id == r.id)
                      .order_by(Transcript.version.desc())).all()


@router.get("/trash")
def trash(db=DB):
    return [dict(**snapshot(db, r), deleted_at=r.deleted_at) for r in db.scalars(
        select(Record).where(Record.deleted_at.is_not(None)).order_by(Record.deleted_at.desc()))]


@router.get("/item/{rid}")
def item(rid: str, db=DB):
    r = find(db, rid)
    return dict(**snapshot(db, r), archived=r.archived_at or r.completed_at,
                deleted_at=r.deleted_at, history=r.history or [],
                versions=[dict(v=t.version, text=t.full_text, model=t.model_version,
                               at=t.created_at) for t in transcripts(db, r)])


@router.get("/item/{rid}/media")
def media(rid: str, revision: int = -1, db=DB):
    r = find(db, rid)
    choices = [h["before"] for h in (r.history or [])]
    if revision == -1:
        key, mime = r.audio_key, r.audio_mime
    else:
        require(0 <= revision < len(choices) and choices[revision], "找不到历史音频", 404)
        key, mime = choices[revision]["key"], choices[revision]["mime"]
    require(key and LocalStorage().path(key).is_file(), "文件不存在", 404)
    return FileResponse(LocalStorage().path(key), media_type=mime, headers={"Cache-Control":"no-store"})


def part_key(user, batch, index):
    return f"admin-staging/{user.id}/{batch}/{index}.part"


@router.put("/upload/{batch}/{index}")
def upload(batch: UUID, index: int, body: bytearray = Depends(read_chunk), user=ADMIN):
    require(0 <= index < 128 and len(body) <= 4194304, "音频超过 512 MB 或分片超过 4 MB")
    path = LocalStorage().path(part_key(user, batch, index))
    path.parent.mkdir(parents=True, exist_ok=True)
    if index == 0:
        for old in path.parent.parent.glob("*/*.part"):
            try:
                if old.stat().st_mtime < time.time() - 86400:
                    old.unlink()
            except FileNotFoundError:
                pass
    temp = path.with_suffix("." + uid())
    temp.write_bytes(body)
    os.replace(temp, path)
    return {"sha256":hashlib.sha256(body).hexdigest()}


class Edit(BaseModel):
    rid: str | None = None
    revision: int = 0
    kind: Literal["patient", "group"]
    staff_id: str
    community_id: str
    actual: datetime
    task_ids: list[str] = Field(default_factory=list)
    group_round: int | None = Field(None, ge=1, le=5)
    note: str = Field("", max_length=4000)
    batch: UUID | None = None
    hashes: list[str] = Field(default_factory=list, max_length=128)
    consent: bool


def cancel(db, r):
    for j in db.scalars(select(Job).where(Job.record_id == r.id, Job.status.in_(ACTIVE))
                        .with_for_update().execution_options(populate_existing=True)):
        j.status = "cancelled"
        j.worker_id = j.lease_until = None


@router.post("/save")
def save(b: Edit, db=DB, user=ADMIN):
    require(b.consent and b.actual.tzinfo, "请确认授权并选择实际时间")
    require(b.rid or b.batch, "请上传音频")
    require(bool(b.batch) == bool(b.hashes), "缺少音频片段")
    parts = []
    if b.batch:
        storage = LocalStorage()
        for i, digest in enumerate(b.hashes):
            key = part_key(user, b.batch, i)
            part = storage.path(key)
            require(part.is_file() and hashlib.sha256(part.read_bytes()).hexdigest() == digest,
                    "音频片段缺失或发生变化，请重新上传", 409)
            parts.append(AudioChunk(segment_no=0, chunk_no=i, audio_key=key))
        temp = Record(id=uid(), created_at=now())
        db.commit()  # No connection held while FFmpeg runs.
        key, size, sha = assemble(temp, parts)
    try:
        if b.batch:
            token = f"admin:{user.id}:{b.batch}"
            old = db.scalar(select(Record).where(Record.idempotency_key == token))
            require(not old, "该文件已提交，请刷新列表", 409)
        if b.rid:
            r = find(db, b.rid, b.revision)
            require(not r.deleted_at, "请先恢复记录", 409)
            before = snapshot(db, r)
        else:
            r = Record(id=uid(), created_by=user.id, consent_recorded_at=now(),
                       archived_at=now(), idempotency_key=token, upload_status="uploaded")
            before = None
        doctor = db.get(User, b.staff_id)
        require(doctor and doctor.role == "staff" and doctor.community_id == b.community_id,
                "请选择本站医护")
        if b.kind == "patient":
            require(b.task_ids and not b.group_round, "请选择患者")
            tasks = db.scalars(select(Task).where(Task.id.in_(b.task_ids),
                eligible(doctor.id, doctor.community_id)).order_by(Task.id).with_for_update()).all()
            require(len({t.patient_id for t in tasks}) == len(b.task_ids)
                    and len({t.event_id for t in tasks}) == 1, "请核对医护分配、活动和患者名单")
            from .models import Patient
            db.execute(select(Patient.id).where(Patient.id.in_([t.patient_id for t in tasks]))
                       .order_by(Patient.id).with_for_update()).all()
        else:
            require(b.group_round and not b.task_ids, "请选择团体场次")
        if before:
            db.execute(delete(RecordTask).where(RecordTask.record_id == r.id))
        r.kind, r.staff_id, r.community_id = b.kind, doctor.id, doctor.community_id
        r.group_round, r.note, r.completed_at = b.group_round, b.note, b.actual
        if parts:
            if before:
                cancel(db, r)
                versions = transcripts(db, r)
                r.audio_floor = versions[0].version if versions else 0
                r.selected_version = None
            r.audio_key, r.audio_bytes, r.audio_sha256 = key, size, sha
            r.audio_mime, r.duration_seconds = "audio/mp4", temp.duration_seconds
        db.add(r)
        db.flush()
        link_tasks(db, r, b.task_ids)
        if parts:
            db.add(Job(record_id=r.id))
        log(db, r, user, "新增" if not before else "替换音频" if parts else "编辑", before)
        rid = r.id
        db.commit()
    except Exception:
        db.rollback()
        if parts:
            storage.path(key).unlink(missing_ok=True)
        raise
    for part in parts:
        storage.path(part.audio_key).unlink(missing_ok=True)
    return {"id":rid}

class Action(BaseModel):
    revision: int
    action: Literal["校正", "采用", "删除", "恢复", "彻底删除"]
    version: int | None = None
    text: str = Field("", max_length=500000)
    confirm: str = ""


@router.post("/item/{rid}")
def change(rid: str, b: Action, db=DB, user=ADMIN):
    r = find(db, rid, b.revision)
    require(bool(r.deleted_at) == (b.action in ("恢复", "彻底删除")), "记录状态已变化", 409)
    before = snapshot(db, r)
    if b.action == "删除":
        cancel(db, r)
        r.deleted_at = now()
    elif b.action == "恢复":
        r.deleted_at = None
        latest = db.scalar(select(Job).where(Job.record_id == rid).order_by(Job.created_at.desc()))
        if not latest or latest.status == "cancelled":
            db.add(Job(record_id=rid))
    elif b.action == "彻底删除":
        require(b.confirm == rid, "请确认要永久清除的记录编号")
        storage = LocalStorage()
        keys = {r.audio_key} | {h["before"]["key"] for h in r.history if h["before"]}
        keys.update(db.scalars(select(AudioChunk.audio_key).where(AudioChunk.record_id == rid)))
        for k in keys:
            if k:
                storage.path(k).unlink(missing_ok=True)
        for model in (AudioChunk, RecordTask, Job, Transcript):
            db.execute(delete(model).where(model.record_id == rid))
        db.add(Audit(action="archive_purge", target_id=rid, user_id=user.id))
        db.delete(r)
        db.commit()
        return {"purged": True}
    else:
        versions = transcripts(db, r)
        if b.action == "校正":
            require(b.text.strip(), "校正文本不能为空")
            r.selected_version = versions[0].version + 1 if versions else 1
            db.add(Transcript(record_id=rid, version=r.selected_version, full_text=b.text.strip(),
                              segments=[], model_version="人工校正"))
        else:
            require(any(t.version == b.version and t.version > r.audio_floor for t in versions),
                    "请选择当前音频的转录")
            r.selected_version = b.version
    log(db, r, user, b.action, before)
    db.commit()
    return {"ok": True}
