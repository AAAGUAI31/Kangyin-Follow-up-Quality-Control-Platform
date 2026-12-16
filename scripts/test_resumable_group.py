"""Synthetic API check for group drafts, chunk retries, merge, and admin playback."""
import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from sqlalchemy import delete, select

from app.db import SessionLocal
from app.models import AudioChunk, Audit, Community, Job, Record, Task, Patient, Transcript, User
from app.security import token_for
from app.storage import LocalStorage
from app.workers.asr_worker import FunASRServerTranscriber, claim, process

BASE = "http://localhost:8000/api/v1"


def call(method, path, token, body=None, headers=None):
    request = urllib.request.Request(BASE + path, data=body, method=method,
        headers={"Authorization": "Bearer " + token, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            return response.status, json.loads(raw) if response.headers.get_content_type() == "application/json" else raw
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def post(path, token, value, headers=None):
    return call("POST", path, token, json.dumps(value).encode(),
                {"Content-Type": "application/json", **(headers or {})})


with SessionLocal() as db:
    site = db.scalar(select(Community).where(Community.code == "A01"))
    doctor = db.scalar(select(User).where(User.community_id == site.id, User.role == "staff"))
    admin = db.scalar(select(User).where(User.role == "admin"))
    staff_token, admin_token = token_for(doctor), token_for(admin)
    device = str(uuid.uuid4())
    created_ids = []
    try:
        status, draft = post("/recordings/draft", staff_token,
            {"kind": "group", "group_round": 2, "consent_confirmed": True, "device_id": device})
        assert status == 200, draft
        record_id = draft["id"]
        created_ids.append(record_id)
        status, _ = post(f"/recordings/{record_id}/abandon", admin_token, {}, {"X-Device-ID": device})
        assert status == 403, "admin must not alter a staff draft"
        status, _ = post("/recordings/draft", staff_token,
            {"kind": "group", "group_round": 3, "consent_confirmed": True, "device_id": device})
        assert status == 409
        with tempfile.TemporaryDirectory() as folder:
            audio = Path(folder) / "synthetic.webm"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=1", "-c:a", "libopus", str(audio)], check=True)
            data = audio.read_bytes()
            midpoint = len(data) // 2
            for index, part in enumerate((data[:midpoint], data[midpoint:])):
                headers = {"X-Content-SHA256": hashlib.sha256(part).hexdigest(),
                    "X-Device-ID": device, "X-Audio-Mime": "audio/webm", "Content-Type": "application/octet-stream"}
                status, result = call("PUT", f"/recordings/{record_id}/segments/0/{index}", staff_token, part, headers)
                assert status == 200, result
                status, result = call("PUT", f"/recordings/{record_id}/segments/0/{index}", staff_token, part, headers)
                assert status == 200 and result["duplicate"] is True
            headers = {"X-Content-SHA256": hashlib.sha256(data).hexdigest(),
                "X-Device-ID": device, "X-Audio-Mime": "audio/webm", "Content-Type": "application/octet-stream"}
            status, result = call("PUT", f"/recordings/{record_id}/segments/1/0", staff_token, data, headers)
            assert status == 200, result
        status, state = call("GET", f"/recordings/{record_id}", staff_token)
        assert status == 200 and len(state["chunks"]) == 3
        status, result = post(f"/recordings/{record_id}/finish", staff_token,
            {"expected": {"0": 2, "1": 1}, "duration_seconds": 2, "note": "synthetic test"}, {"X-Device-ID": device})
        assert status == 200 and result["draft_state"] == "finalized", result
        with SessionLocal() as check:
            assert check.scalar(select(Job).where(Job.record_id == record_id)) is not None
        status, result = call("GET", f"/recordings/{record_id}/audio", admin_token)
        assert status == 200 and len(result) > 100
        with tempfile.NamedTemporaryFile(suffix=".m4a") as merged:
            merged.write(result)
            merged.flush()
            duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", merged.name], text=True))
            assert 1.8 <= duration <= 2.3, duration
        status, result = call("GET", "/recordings", admin_token)
        assert status == 200 and any(item["id"] == record_id for item in result)
        if "--transcribe" in sys.argv:
            claimed = claim()
            assert claimed is not None and claimed[1] == record_id, claimed
            process(FunASRServerTranscriber(), *claimed)
            with SessionLocal() as check:
                job = check.scalar(select(Job).where(Job.record_id == record_id))
                assert job.status == "completed", (job.status, job.last_error)
            status, transcripts = call("GET", f"/recordings/{record_id}/transcript", admin_token)
            assert status == 200 and len(transcripts) == 1, transcripts
        with SessionLocal() as check:
            task = check.scalar(select(Task).join(Patient).where(Patient.community_id == site.id))
        status, patient_draft = post("/recordings/draft", staff_token,
            {"kind": "patient", "task_id": task.id, "consent_confirmed": True, "device_id": device})
        assert status == 200, patient_draft
        created_ids.append(patient_draft["id"])
        status, result = post(f"/recordings/{patient_draft['id']}/abandon", staff_token, {}, {"X-Device-ID": device})
        assert status == 200 and result["status"] == "abandoned"
        print("PASS: one draft, idempotent chunks, resumed segment merge, admin playback, patient abandon"+
              (", FunASR transcription" if "--transcribe" in sys.argv else ""))
    finally:
        with SessionLocal.begin() as cleanup:
            records = cleanup.scalars(select(Record).where(Record.id.in_(created_ids))).all()
            keys = [record.audio_key for record in records if record.audio_key]
            chunks = cleanup.scalars(select(AudioChunk).where(AudioChunk.record_id.in_(created_ids))).all()
            keys += [chunk.audio_key for chunk in chunks]
            cleanup.execute(delete(Transcript).where(Transcript.record_id.in_(created_ids)))
            cleanup.execute(delete(Job).where(Job.record_id.in_(created_ids)))
            cleanup.execute(delete(Audit).where(Audit.target_id.in_(created_ids)))
            cleanup.execute(delete(AudioChunk).where(AudioChunk.record_id.in_(created_ids)))
            cleanup.execute(delete(Record).where(Record.id.in_(created_ids)))
        for key in keys:
            LocalStorage().path(key).unlink(missing_ok=True)
