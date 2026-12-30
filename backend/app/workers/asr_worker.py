import os
import socket
import time
import threading
import json
import subprocess
import tempfile
import urllib.request
import uuid
from pathlib import Path
from datetime import timedelta
from sqlalchemy import select, update, or_
from app.db import SessionLocal
from app.models import Job, Record, Transcript, now
from app.storage import LocalStorage

WORKER_ID = socket.gethostname() + ":" + str(os.getpid())

class MockTranscriber:
    def transcribe(self, audio_path):
        return {"full_text": "模拟转录：随访录音已归档。", "segments": [{"start_ms": 0, "end_ms": 1000, "text": "模拟转录：随访录音已归档。"}], "model": "mock-v1", "language": "zh"}

class FunASRTranscriber:
    def __init__(self):
        from funasr import AutoModel
        self.model_name = os.environ.get("ASR_MODEL", "paraformer-zh")
        self.model = AutoModel(model=self.model_name, vad_model="fsmn-vad", punc_model="ct-punc", device=os.environ.get("ASR_DEVICE", "cpu"), disable_update=True)

    def transcribe(self, audio_path):
        result = self.model.generate(input=str(audio_path), batch_size_s=60, sentence_timestamp=True)[0]
        text = result.get("text", "")
        segments = [{"start_ms": int(s.get("start", 0)), "end_ms": int(s.get("end", 0)), "text": s.get("text", "")} for s in result.get("sentence_info", [])]
        if not segments: segments = [{"start_ms": 0, "end_ms": 0, "text": text}]
        return {"full_text": text, "segments": segments, "model": self.model_name, "language": "zh"}

class FunASRServerTranscriber:
    def __init__(self):
        self.url = os.environ.get("ASR_SERVER_URL", "http://host.docker.internal:10095/v1/audio/transcriptions")
        self.model_name = os.environ.get("ASR_MODEL", "sensevoice")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def transcribe(self, audio_path):
        if Path(audio_path).suffix.lower() != ".wav":
            with tempfile.TemporaryDirectory(prefix="followup-asr-") as temporary:
                wav_path = Path(temporary) / "audio.wav"
                converted = subprocess.run(
                    ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                     "-i", str(audio_path), "-vn", "-ac", "1", "-ar", "16000",
                     "-c:a", "pcm_s16le", str(wav_path)],
                    capture_output=True, text=True, timeout=3600,
                )
                if converted.returncode != 0:
                    raise RuntimeError("录音格式转换失败：" + converted.stderr.strip()[:500])
                return self._transcribe_wav(wav_path)
        return self._transcribe_wav(audio_path)

    def _transcribe_wav(self, audio_path):
        boundary = "----followup-" + uuid.uuid4().hex
        name = Path(audio_path).name
        mime = {".webm": "audio/webm", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".mp3": "audio/mpeg"}.get(Path(audio_path).suffix, "application/octet-stream")
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\nContent-Type: {mime}\r\n\r\n".encode() + Path(audio_path).read_bytes() + f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{self.model_name}\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\nverbose_json\r\n--{boundary}--\r\n".encode())
        request = urllib.request.Request(self.url, body, {"Content-Type": "multipart/form-data; boundary=" + boundary}, method="POST")
        with self.opener.open(request, timeout=3600) as response:
            result = json.load(response)
        segments = [{"start_ms": int(float(s.get("start", 0)) * 1000), "end_ms": int(float(s.get("end", 0)) * 1000), "text": s.get("text", "")} for s in result.get("segments", [])]
        text = result.get("text", "")
        if not segments: segments = [{"start_ms": 0, "end_ms": 0, "text": text}]
        return {"full_text": text, "segments": segments, "model": "funasr-server:" + self.model_name, "language": "zh"}

def claim():
    with SessionLocal.begin() as db:
        cutoff = now()
        db.execute(update(Job).where(Job.status == "processing", Job.lease_until < cutoff).values(status="queued", worker_id=None, lease_until=None))
        job = db.scalar(select(Job).where(Job.status.in_(["queued", "retry_wait"]), Job.available_at <= cutoff).order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
        if not job: return None
        job.status = "processing"; job.worker_id = WORKER_ID; job.attempts += 1; job.lease_until = cutoff + timedelta(minutes=5)
        return job.id, job.record_id

def process(transcriber, job_id, record_id):
    stop_heartbeat = threading.Event()
    def heartbeat():
        while not stop_heartbeat.wait(60):
            with SessionLocal.begin() as db:
                job = db.get(Job, job_id)
                if not job or job.status != "processing" or job.worker_id != WORKER_ID: return
                job.lease_until = now() + timedelta(minutes=5)
    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()
    try:
        with SessionLocal() as db:
            record = db.get(Record, record_id)
            audio = LocalStorage().path(record.audio_key)
        result = transcriber.transcribe(audio)
        with SessionLocal.begin() as db:
            db.get(Record, record_id, with_for_update=True)
            job = db.get(Job, job_id, with_for_update=True)
            if not job or job.status != "processing" or job.worker_id != WORKER_ID: return
            version = len(db.scalars(select(Transcript).where(Transcript.record_id == record_id)).all()) + 1
            db.add(Transcript(record_id=record_id, version=version, full_text=result["full_text"], segments=result["segments"], model_version=result["model"], language=result.get("language", "zh")))
            job.status = "completed"; job.lease_until = None; job.last_error = None
    except Exception as exc:
        with SessionLocal.begin() as db:
            db.get(Record, record_id, with_for_update=True)
            job = db.get(Job, job_id, with_for_update=True)
            if not job or job.status != "processing" or job.worker_id != WORKER_ID: return
            job.last_error = str(exc)[:2000]
            job.status = "failed" if job.attempts >= 3 else "retry_wait"
            job.available_at = now() + timedelta(seconds=60 * job.attempts)
            job.lease_until = None
    finally:
        stop_heartbeat.set()

def main():
    backend = os.environ.get("ASR_BACKEND", "mock")
    if backend == "mock": transcriber = MockTranscriber()
    elif backend == "funasr": transcriber = FunASRTranscriber()
    elif backend == "server": transcriber = FunASRServerTranscriber()
    else: raise RuntimeError("Unsupported ASR_BACKEND: " + backend)
    while True:
        item = claim()
        if item: process(transcriber, *item)
        else: time.sleep(5)

if __name__ == "__main__": main()

