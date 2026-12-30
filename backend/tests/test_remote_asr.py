import os
import unittest
from datetime import timedelta
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import remote_asr as api
from app.db import Base
from app.models import Record, Job, Transcript, now


class Remote(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine, expire_on_commit=False)
        self.addCleanup(self.db.close)
        self.db.add(Record(id="r", staff_id="d", created_by="d", consent_recorded_at=now()))
        self.job = Job(record_id="r", created_at=now()-timedelta(hours=25))
        self.db.add(self.job)
        self.db.commit()

    def test_token(self):
        with patch.dict(os.environ, REMOTE_ASR_TOKEN=""):
            with self.assertRaises(HTTPException):
                api.authenticate("Bearer ")
        with patch.dict(os.environ, REMOTE_ASR_TOKEN="a"*40):
            api.authenticate("Bearer "+"a"*40)
            with self.assertRaises(HTTPException):
                api.authenticate("Bearer wrong")

    def test_recovery(self):
        db, job = self.db, self.job
        first = api.claim(db)
        self.assertIsNone(api.claim(db))
        api.heartbeat(api.held(job.id, first["lease"], db), db)
        job.lease_until = now()-timedelta(seconds=1)
        db.commit()
        second = api.claim(db)
        with self.assertRaises(HTTPException):
            api.held(job.id, first["lease"], db)
        api.fail(api.held(job.id, second["lease"], db), db)
        self.assertIsNone(api.claim(db))
        self.assertEqual(len(api.overview(db)["overdue"]), 1)
        job.available_at = now()-timedelta(seconds=1)
        db.commit()
        last = api.claim(db)
        api.complete(api.Result(full_text="测试", segments=[], model="test"),
                     api.held(job.id, last["lease"], db), db)
        with self.assertRaises(HTTPException):
            api.held(job.id, last["lease"], db)
        self.assertEqual(len(db.scalars(select(Transcript)).all()), 1)
        self.assertFalse(api.overview(db)["overdue"])

    def test_new_retry_supersedes_failed(self):
        self.job.status = "failed"
        self.db.add(Job(record_id="r"))
        self.db.commit()
        self.assertEqual(api.overview(self.db), {"counts":{"queued":1}, "overdue":[]})
