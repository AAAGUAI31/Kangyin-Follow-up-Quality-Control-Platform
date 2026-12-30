"""Resumable drafts shared by patient follow-ups and group activities."""
import hashlib
import math
import wave
import os
import re
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import AudioChunk, Audit, Community, Job, Record, Transcript, User, now
from .security import current_user, db_session, admin
from .storage import LocalStorage
from .participants import link_tasks, rosters, validate_tasks, can_read

router = APIRouter(prefix="/api/v1/recordings")


class StartDraft(BaseModel):
    kind: str
    task_id: str | None = None
    task_ids: list[str] | None = None
    group_round: int | None = Field(default=None, ge=1, le=5)
    consent_confirmed: bool
    device_id: str = Field(min_length=16, max_length=80)


class EndDraft(BaseModel):
    expected: dict[int, int]
    duration_seconds: int = Field(ge=1, le=7200)
    note: str = Field(default="", max_length=4000)


def describe(db, record):
    chunks = db.scalars(select(AudioChunk).where(AudioChunk.record_id == record.id).order_by(
        AudioChunk.segment_no, AudioChunk.chunk_no)).all()
    roster = rosters(db, [record.id])[record.id]
    return {**roster, "id": record.id, "kind": record.kind,
            "task_id": roster["task_ids"][0] if roster["task_ids"] else None,
            "community_id": record.community_id, "group_round": record.group_round,
            "staff_id": record.staff_id, "device_id": record.device_id,
            "draft_state": record.draft_state, "created_at": record.created_at,
            "completed_at": record.completed_at, "duration_seconds": record.duration_seconds,
            "upload_status": record.upload_status,
            "chunks": [{"segment": c.segment_no, "index": c.chunk_no, "sha256": c.sha256,
                        "size": c.size} for c in chunks]}


def get_own(db, record_id, user, device_id=None):
    record = db.get(Record, record_id)
    if not record or record.deleted_at or (user.role != "admin" and record.staff_id != user.id):
        raise HTTPException(404, "录音不存在")
    if record.kind == "patient" and user.role != "admin" and not db.scalar(
            select(Record.id).where(Record.id == record.id, can_read(user))):
        raise HTTPException(403, "无权访问此记录")
    if device_id is not None and record.device_id != device_id:
        raise HTTPException(409, "此草稿只能在原设备续录")
    return record


def get_writable(db, record_id, user, device_id):
    if user.role != "staff":
        raise HTTPException(403, "仅录音医护可以修改草稿")
    return get_own(db, record_id, user, device_id)


@router.get("/draft")
def active_draft(db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = db.scalar(select(Record).where(Record.staff_id == user.id,
        Record.draft_state.in_(["draft", "ending"])).order_by(Record.created_at.desc()))
    return describe(db, get_own(db, record.id, user)) if record else None


@router.post("/draft")
def start_draft(body: StartDraft, db: Session = Depends(db_session), user: User = Depends(current_user)):
    if user.role != "staff": raise HTTPException(403, "请选择随访医生")
    if not body.consent_confirmed: raise HTTPException(422, "请先确认录音授权")
    ids = []
    if body.kind == "patient":
        if body.group_round is not None or (body.task_id is not None and body.task_ids is not None):
            raise HTTPException(422, "患者任务参数无效")
        ids = [body.task_id] if body.task_id else body.task_ids
        validate_tasks(db, ids, user)
        community_id = user.community_id
    elif body.kind == "group":
        if body.task_id is not None or body.task_ids is not None or body.group_round is None:
            raise HTTPException(422, "请选择第 1 至 5 次团体活动")
        community_id = user.community_id
    else:
        raise HTTPException(422, "录音类型无效")
    existing = db.scalar(select(Record).where(Record.staff_id == user.id,
        Record.draft_state.in_(["draft", "ending"])))
    if existing: raise HTTPException(409, "已有未完成录音，请先继续或放弃")
    record = Record(kind=body.kind, community_id=community_id,
        group_round=body.group_round, staff_id=user.id, created_by=user.id,
        consent_recorded_at=now(), draft_state="draft", device_id=body.device_id)
    db.add(record)
    try:
        db.flush()
        link_tasks(db, record, ids)
        db.add(Audit(user_id=user.id, action="start_recording", target_id=record.id)); db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "已有未完成录音，请先继续或放弃")
    return describe(db, record)


@router.get("/{record_id}")
def detail(record_id: str, db: Session = Depends(db_session), user: User = Depends(current_user)):
    return describe(db, get_own(db, record_id, user))


async def read_chunk(request: Request) -> bytearray:
    # Finish network I/O before opening a transaction or locking a draft.
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > 32 * 1024 * 1024:
            raise HTTPException(413, "片段为空或超过 32 MB")
        body.extend(part)
    if not body:
        raise HTTPException(413, "片段为空或超过 32 MB")
    return body


@router.put("/{record_id}/segments/{segment_no}/{chunk_no}")
def upload_chunk(record_id: str, segment_no: int, chunk_no: int, body: bytearray = Depends(read_chunk),
    x_content_sha256: str = Header(...), x_device_id: str = Header(...),
    x_audio_mime: str = Header(...), db: Session = Depends(db_session),
    user: User = Depends(current_user)):
    if not (0 <= segment_no < 100 and 0 <= chunk_no < 3000):
        raise HTTPException(422, "片段序号无效")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", x_content_sha256):
        raise HTTPException(422, "SHA-256 无效")
    if x_audio_mime.split(";", 1)[0] not in ("audio/webm", "audio/mp4", "audio/ogg", "audio/mpeg",
                                               "audio/wav", "audio/aac", "audio/flac", "audio/amr", "audio/3gpp"):
        raise HTTPException(415, "不支持的录音格式")
    digest = hashlib.sha256(body).hexdigest()
    if digest != x_content_sha256.lower(): raise HTTPException(422, "片段校验失败")
    get_writable(db, record_id, user, x_device_id)
    record = db.scalar(select(Record).where(Record.id == record_id).with_for_update().execution_options(populate_existing=True))
    if record.draft_state not in ("draft", "ending"):
        raise HTTPException(409, "录音已结束")
    existing = db.scalar(select(AudioChunk).where(AudioChunk.record_id == record_id,
        AudioChunk.segment_no == segment_no, AudioChunk.chunk_no == chunk_no))
    if existing:
        if existing.sha256 != digest: raise HTTPException(409, "该片段序号已有不同内容")
        return {"saved": True, "duplicate": True}
    used = db.scalar(select(func.coalesce(func.sum(AudioChunk.size), 0)).where(AudioChunk.record_id == record_id))
    if used + len(body) > 512 * 1024 * 1024:
        raise HTTPException(413, "录音总量超过 512 MB")
    key = f"chunks/{record_id}/{segment_no:03d}/{chunk_no:05d}.bin"
    path = LocalStorage().path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".part")
    temporary.write_bytes(body)
    os.replace(temporary, path)
    db.add(AudioChunk(record_id=record_id, segment_no=segment_no, chunk_no=chunk_no,
        audio_key=key, sha256=digest, size=len(body), mime=x_audio_mime))
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, "片段上传冲突")
    return {"saved": True, "duplicate": False}


@router.post("/{record_id}/abandon")
def abandon(record_id: str, x_device_id: str = Header(...), db: Session = Depends(db_session),
            user: User = Depends(current_user)):
    record = get_writable(db, record_id, user, x_device_id)
    if record.draft_state == "finalized": raise HTTPException(409, "已归档录音不能放弃")
    if record.draft_state == "abandoned": return {"status": "abandoned"}
    chunks = db.scalars(select(AudioChunk).where(AudioChunk.record_id == record_id)).all()
    keys = [chunk.audio_key for chunk in chunks]
    record.draft_state = "abandoned"
    db.add(Audit(user_id=user.id, action="abandon_recording", target_id=record.id))
    for chunk in chunks: db.delete(chunk)
    db.commit()
    storage = LocalStorage()
    for key in keys: storage.path(key).unlink(missing_ok=True)
    return {"status": "abandoned"}


def assemble(record, chunks):
    storage = LocalStorage()
    groups = defaultdict(list)
    for chunk in chunks: groups[chunk.segment_no].append(chunk)
    with tempfile.TemporaryDirectory(prefix="followup-merge-", dir=storage.root) as folder:
        root = Path(folder)
        wavs = []
        frames = 0
        for segment_no in sorted(groups):
            ordered = sorted(groups[segment_no], key=lambda item: item.chunk_no)
            source = root / f"{segment_no}.source"
            with source.open("wb") as output:
                for chunk in ordered:
                    with storage.path(chunk.audio_key).open("rb") as part:
                        for block in iter(lambda: part.read(1024 * 1024), b""):
                            output.write(block)
            wav = root / f"{segment_no}.wav"
            result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error",
                "-protocol_whitelist", "file", "-format_whitelist", "mov,mp3,wav,matroska,ogg,aac,flac,amr",
                "-i", str(source), "-map", "0:a:0", "-vn", "-t", str(7201 - frames / 16000),
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
                capture_output=True, text=True, timeout=900)
            if result.returncode: raise HTTPException(422, "无法读取音频，请检查文件或转换为 MP3、M4A 后重试")
            with wave.open(str(wav), "rb") as decoded:
                frames += decoded.getnframes()
            if frames > 7200 * 16000:
                raise HTTPException(422, "音频时长不能超过 2 小时")
            wavs.append(wav)
        if not frames:
            raise HTTPException(422, "音频没有可播放的内容")
        record.duration_seconds = math.ceil(frames / 16000)
        listing = root / "files.txt"
        listing.write_text("".join(f"file '{wav}'\n" for wav in wavs), encoding="utf-8")
        output = root / "final.m4a"
        result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "concat",
            "-safe", "0", "-i", str(listing), "-c:a", "aac", "-b:a", "48k",
            "-movflags", "+faststart", str(output)], capture_output=True, text=True, timeout=900)
        if result.returncode or not output.is_file():
            raise HTTPException(422, "录音合成失败：" + result.stderr[-300:])
        key = record.created_at.strftime("%Y/%m/") + record.id + ".m4a"
        target = storage.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with output.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""): digest.update(block)
        os.replace(output, target)
        return key, target.stat().st_size, digest.hexdigest()


@router.post("/{record_id}/finish")
def finish(record_id: str, body: EndDraft, x_device_id: str = Header(...),
           db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = get_writable(db, record_id, user, x_device_id)
    record = db.scalar(select(Record).where(Record.id == record_id).with_for_update().execution_options(populate_existing=True))
    if record.draft_state == "finalized": return describe(db, record)
    if record.draft_state not in ("draft", "ending"):
        raise HTTPException(409, "草稿已放弃")
    if len(body.expected) > 100 or any(segment < 0 or segment >= 100 or count < 1 or count > 3000
                                      for segment, count in body.expected.items()):
        raise HTTPException(422, "片段数量无效")
    chunks = db.scalars(select(AudioChunk).where(AudioChunk.record_id == record_id)).all()
    actual = defaultdict(set)
    for chunk in chunks: actual[chunk.segment_no].add(chunk.chunk_no)
    if not chunks or {int(k): set(range(v)) for k, v in body.expected.items()} != dict(actual):
        raise HTTPException(409, "片段尚未全部同步，请稍后重试")
    if sum(chunk.size for chunk in chunks) > 512 * 1024 * 1024:
        raise HTTPException(413, "录音总量超过 512 MB")
    if record.kind == "patient":
        ids = rosters(db, [record.id])[record.id]["task_ids"]
        validate_tasks(db, ids, user, lock=True)
    key, size, digest = assemble(record, chunks)
    record.audio_key = key; record.audio_bytes = size; record.audio_sha256 = digest
    record.audio_mime = "audio/mp4"; record.upload_status = "uploaded"
    record.archived_at = record.completed_at = now()
    record.note = body.note; record.draft_state = "finalized"
    db.add(Job(record_id=record.id, status="queued"))
    db.add(Audit(user_id=user.id, action="finish_recording", target_id=record.id))
    db.commit()
    for chunk in chunks: LocalStorage().path(chunk.audio_key).unlink(missing_ok=True)
    return describe(db, record)


@router.get("/{record_id}/audio")
def recording_audio(record_id: str, db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = get_own(db, record_id, user)
    if not record.audio_key: raise HTTPException(404, "录音尚未归档")
    db.add(Audit(user_id=user.id, action="play_audio", target_id=record.id)); db.commit()
    return FileResponse(LocalStorage().path(record.audio_key), media_type=record.audio_mime or "audio/mp4")


@router.get("/{record_id}/transcript")
def recording_transcript(record_id: str, db: Session = Depends(db_session), user: User = Depends(current_user)):
    record = get_own(db, record_id, user)
    return [{"version": row.version, "full_text": row.full_text, "created_at": row.created_at}
            for row in db.scalars(select(Transcript).where(Transcript.record_id == record_id, Transcript.version > record.audio_floor)
                                  .order_by((Transcript.version == record.selected_version).desc(), Transcript.version.desc()))]


@router.get("")
def group_records(community_id: str | None = None, group_round: int | None = None,
    db: Session = Depends(db_session), user: User = Depends(admin)):
    query = select(Record, Community, User).join(Community, Record.community_id == Community.id).join(
        User, Record.staff_id == User.id).where(Record.kind == "group", Record.deleted_at.is_(None))
    if community_id: query = query.where(Record.community_id == community_id)
    if group_round: query = query.where(Record.group_round == group_round)
    result = []
    for record, community, doctor in db.execute(query.order_by(Record.completed_at.desc().nullslast())):
        job = db.scalar(select(Job).where(Job.record_id == record.id).order_by(Job.created_at.desc()))
        result.append({"id": record.id, "community_id": community.id,
            "community_name": community.name, "doctor_name": doctor.display_name,
            "group_round": record.group_round, "created_at": record.created_at,
            "completed_at": record.completed_at, "duration_seconds": record.duration_seconds,
            "draft_state": record.draft_state, "transcription_status": job.status if job else "not_started",
            "note": record.note})
    return result
