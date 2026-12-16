"""Verify 600 queued jobs drain without loss; cleans its synthetic records."""
from sqlalchemy import delete, func, select
from app.db import SessionLocal
from app.participants import link_tasks, rosters
from app.models import Job, Record, Transcript, now
from app.workers.asr_worker import claim, process, MockTranscriber

MARKER = "SYNTHETIC_QUEUE_600_TEST"

def cleanup():
    with SessionLocal.begin() as db:
        ids = db.scalars(select(Record.id).where(Record.note == MARKER)).all()
        if ids:
            db.execute(delete(Transcript).where(Transcript.record_id.in_(ids)))
            db.execute(delete(Job).where(Job.record_id.in_(ids)))
            db.execute(delete(Record).where(Record.id.in_(ids)))

def main():
    cleanup()
    with SessionLocal.begin() as db:
        source = db.scalar(select(Record).where(Record.audio_key.is_not(None), Record.kind == "patient").limit(1))
        assert source, "a synthetic uploaded recording is required"
        task_ids = rosters(db, [source.id])[source.id]["task_ids"]
        for _ in range(600):
            record = Record(staff_id=source.staff_id, created_by=source.created_by, consent_recorded_at=now(), completed_at=now(), audio_key=source.audio_key, audio_sha256=source.audio_sha256, audio_bytes=source.audio_bytes, audio_mime=source.audio_mime, upload_status="uploaded", duration_seconds=1, note=MARKER)
            db.add(record); db.flush()
            link_tasks(db, record, task_ids)
            db.add(Job(record_id=record.id, status="queued"))
    try:
        with SessionLocal() as db:
            ids = db.scalars(select(Record.id).where(Record.note == MARKER)).all()
            assert len(ids) == 600
        processed = 0
        transcriber = MockTranscriber()
        while processed < 600:
            item = claim()
            assert item, f"queue empty after {processed} jobs"
            assert item[1] in ids, "claimed unrelated job"
            process(transcriber, *item)
            processed += 1
        with SessionLocal() as db:
            completed = db.scalar(select(func.count()).select_from(Job).where(Job.record_id.in_(ids), Job.status == "completed"))
            transcripts = db.scalar(select(func.count()).select_from(Transcript).where(Transcript.record_id.in_(ids)))
            assert completed == transcripts == 600, (completed, transcripts)
        print("PASS: 600 jobs queued, claimed, transcribed, and persisted")
    finally:
        cleanup()

if __name__ == "__main__": main()
