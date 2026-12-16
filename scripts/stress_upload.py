"""Concurrent upload test with fictional seeded tasks and synthetic WAV audio."""
import concurrent.futures
import hashlib
import io
import os
import time
import uuid
import wave
from smoke_test import call, login

def wav_bytes():
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(16000)
        audio.writeframes(b"\0\0" * 16000)
    return output.getvalue()

def submit(task, token, audio, digest):
    status, record = call("POST", "/followups", token, {"task_id": task["id"], "consent_confirmed": True}, {"Idempotency-Key": str(uuid.uuid4())})
    assert status == 200, record
    record_id = record["id"]
    boundary = "----stress" + uuid.uuid4().hex
    body = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="stress.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + audio + f'\r\n--{boundary}--\r\n'.encode()
    headers = {"X-Content-SHA256": digest, "Content-Type": f"multipart/form-data; boundary={boundary}"}
    status, uploaded = call("POST", f"/followups/{record_id}/audio", token, body, headers)
    assert status == 200 and uploaded["audio_sha256"] == digest and uploaded["audio_bytes"] == len(audio), uploaded
    status, finalized = call("POST", f"/followups/{record_id}/finalize", token, {"duration_seconds": 1})
    assert status == 200 and finalized["upload_status"] == "uploaded", finalized
    return record_id

def main():
    token = login("aaaguai", os.environ["ADMIN_PASSWORD"])
    status, tasks = call("GET", "/tasks", token)
    assert status == 200 and len(tasks) >= 115
    audio = wav_bytes(); digest = hashlib.sha256(audio).hexdigest()
    cursor = 0
    for workers in (5, 10, 20, 30, 50):
        batch = tasks[cursor:cursor+workers]; cursor += workers
        started = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            ids = list(executor.map(lambda task: submit(task, token, audio, digest), batch))
        assert len(set(ids)) == workers
        print(f"PASS: {workers} concurrent uploads, {time.monotonic()-started:.1f}s", flush=True)

if __name__ == "__main__": main()
