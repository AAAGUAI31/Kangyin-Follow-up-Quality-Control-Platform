"""Report missing and orphaned audio without deleting patient data."""
import hashlib
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Record
from app.storage import LocalStorage

def main():
    storage = LocalStorage()
    with SessionLocal() as db:
        records = db.scalars(select(Record).where(Record.audio_key.is_not(None))).all()
    known = set()
    failures = []
    for record in records:
        path = storage.path(record.audio_key)
        known.add(path)
        if not path.is_file(): failures.append((record.id, "missing")); continue
        digest = hashlib.sha256()
        with path.open("rb") as audio:
            for chunk in iter(lambda: audio.read(1024 * 1024), b""): digest.update(chunk)
        if digest.hexdigest() != record.audio_sha256: failures.append((record.id, "hash_mismatch"))
    for path in storage.root.rglob("*"):
        if path.is_file() and path not in known: failures.append((str(path), "orphan"))
    for key, issue in failures: print(issue, key)
    print(f"checked={len(records)} issues={len(failures)}")
    raise SystemExit(1 if failures else 0)

if __name__ == "__main__": main()
