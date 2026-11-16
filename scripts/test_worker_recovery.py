"""Exercise expired lease recovery and retry on fictional demo records.

Run with the normal worker stopped, inside the API container.
"""
from datetime import timedelta
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Job, Record, Transcript, now
from app.workers.asr_worker import claim, process, MockTranscriber

class FailingTranscriber:
    def transcribe(self, audio_path):
        raise RuntimeError("synthetic ASR failure")

def main():
    with SessionLocal.begin() as db:
        record = db.scalar(select(Record).where(Record.completed_at.is_not(None)).order_by(Record.created_at.desc()).limit(1))
        assert record, "seeded recording required"
        record_id = record.id
        previous = len(db.scalars(select(Transcript).where(Transcript.record_id == record_id)).all())
        expired = Job(record_id=record_id, status="processing", attempts=1, worker_id="stopped-worker", lease_until=now()-timedelta(seconds=1), available_at=now())
        db.add(expired)
        db.flush()
        job_id = expired.id
    claimed = claim()
    assert claimed == (job_id, record_id), claimed
    process(FailingTranscriber(), *claimed)
    with SessionLocal.begin() as db:
        job = db.get(Job, job_id)
        assert job.status == "retry_wait" and job.attempts == 2 and "synthetic ASR failure" in job.last_error
        job.available_at = now()-timedelta(seconds=1)
    claimed = claim()
    assert claimed == (job_id, record_id), claimed
    process(MockTranscriber(), *claimed)
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        versions = db.scalars(select(Transcript).where(Transcript.record_id == record_id)).all()
        assert job.status == "completed" and job.attempts == 3 and len(versions) == previous+1
    print("PASS: expired lease, failure, retry, preserved transcript versions")

if __name__ == "__main__": main()
