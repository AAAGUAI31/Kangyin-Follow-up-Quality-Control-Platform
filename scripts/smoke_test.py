"""Run against the local Mock ASR stack using only fictional seeded accounts."""
import hashlib
import io
import json
import os
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path

BASE = os.environ.get("SMOKE_BASE_URL", "http://localhost:8080/api/v1")

def call(method, path, token=None, body=None, headers=None):
    supplied = dict(headers or {})
    if token: supplied["Authorization"] = "Bearer " + token
    if isinstance(body, dict):
        body = json.dumps(body).encode()
        supplied["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, body, supplied, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            raw = response.read()
            content_type = response.headers.get("Content-Type", "")
            if "application/json" in content_type:
                return response.status, json.loads(raw)
            if content_type.startswith("audio/"):
                return response.status, raw
            return response.status, raw.decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())

def login(username, password):
    status, result = call("POST", "/auth/login", body={"username": username, "password": password})
    assert status == 200, result
    return result["access_token"]

def select_staff(username):
    status, directory = call("GET", "/staff/directory")
    assert status == 200, directory
    doctor = next(d for d in directory["doctors"] if d.get("username") == username)
    status, result = call("POST", "/staff/select/" + doctor["id"])
    assert status == 200, result
    return result["access_token"]

def wait_for_health():
    for _ in range(30):
        try:
            if call("GET", "/health")[0] == 200:
                return
        except urllib.error.URLError:
            time.sleep(2)
    raise RuntimeError("API did not become healthy")

def main():
    wait_for_health()
    staff = select_staff("staff01")
    other = select_staff("staff02")
    administrator = login("aaaguai", os.environ["ADMIN_PASSWORD"])
    status, tasks = call("GET", "/tasks", staff)
    assert status == 200 and tasks, (status, tasks)
    task = tasks[0]
    key = str(uuid.uuid4())
    payload = {"task_id": task["id"], "consent_confirmed": True}
    status, first = call("POST", "/followups", staff, payload, {"Idempotency-Key": key})
    assert status == 200, first
    status, again = call("POST", "/followups", staff, payload, {"Idempotency-Key": key})
    assert status == 200 and again["id"] == first["id"]
    record_id = first["id"]
    status, _ = call("GET", "/followups/" + record_id, other)
    assert status == 403, "cross-community access was allowed"
    sound = io.BytesIO()
    with wave.open(sound, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\0\0" * 16000)
    audio_file = os.environ.get("SMOKE_AUDIO_FILE")
    audio = Path(audio_file).read_bytes() if audio_file else sound.getvalue()
    boundary = "----followup" + uuid.uuid4().hex
    multipart = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"test.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode() + audio + f"\r\n--{boundary}--\r\n".encode())
    headers = {"X-Content-SHA256": hashlib.sha256(audio).hexdigest(), "Content-Type": f"multipart/form-data; boundary={boundary}"}
    bad_headers = dict(headers, **{"X-Content-SHA256": "0" * 64})
    status, _ = call("POST", f"/followups/{record_id}/audio", staff, multipart, bad_headers)
    assert status == 422, "bad hash was accepted"
    status, uploaded = call("POST", f"/followups/{record_id}/audio", staff, multipart, headers)
    assert status == 200 and uploaded["upload_status"] == "uploaded", uploaded
    status, duplicate = call("POST", f"/followups/{record_id}/audio", staff, multipart, headers)
    assert status == 200 and duplicate["id"] == record_id
    status, retrieved_audio = call("GET", f"/followups/{record_id}/audio", administrator)
    assert status == 200 and hashlib.sha256(retrieved_audio).hexdigest() == headers["X-Content-SHA256"], "audio playback bytes mismatch"
    status, _ = call("GET", f"/followups/{record_id}/audio", other)
    assert status == 403, "cross-community audio access was allowed"
    status, finalized = call("POST", f"/followups/{record_id}/finalize", staff, {"duration_seconds": 3, "note": "自动验收"})
    assert status == 200 and finalized["transcription_status"] in ("queued", "processing", "completed"), finalized
    for _ in range(150):
        status, transcripts = call("GET", f"/followups/{record_id}/transcript", administrator)
        if transcripts: break
        time.sleep(2)
    assert status == 200 and transcripts, "ASR did not complete"
    if audio_file:
        assert transcripts[0]["full_text"].strip(), "Speech audio produced no transcription"
        print("Transcript:", transcripts[0]["full_text"][:200])
    status, export = call("GET", "/followups/export", administrator)
    assert status == 200 and record_id in export, export
    if audio_file:
        assert transcripts[0]["full_text"] in export, "export omitted the transcript"
    status, retried = call("POST", f"/followups/{record_id}/retry-transcription", administrator)
    assert status == 200 and retried["status"] == "queued", retried
    for _ in range(150):
        status, versions = call("GET", f"/followups/{record_id}/transcript", administrator)
        if len(versions) >= 2: break
        time.sleep(2)
    assert status == 200 and len(versions) >= 2 and versions[0]["version"] == 2, "retry did not preserve transcript versions"
    print("PASS: task, authorization, idempotent upload, finalize, transcription, export")

if __name__ == "__main__": main()
