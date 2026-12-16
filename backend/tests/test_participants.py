import asyncio
import csv
import hashlib
import io
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from app.workers import asr_worker
from app import recordings as rec, main
from app.db import Base
from app.models import Community, User, Event, Patient, Task, Record, RecordTask, Job, Transcript


class JointVisit(unittest.TestCase):
    device = "test-device-0001"

    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        db = self.db = Session(engine, expire_on_commit=False)
        self.addCleanup(db.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict("os.environ", AUDIO_ROOT=folder.name, UPLOAD_TMP_ROOT=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.user = User(id="d", community_id="c", role="staff", display_name="医生", username="d", password_hash="")
        db.add_all([self.user, Community(id="c", code="c", name="站点"), Event(id="e",name="活动")])
        for i in range(20):
            db.add(Patient(id=str(i), community_id="c", patient_code=f"{i:05}", name=f"患者{i}"))
            db.add(Task(id=str(i), patient_id=str(i), event_id="e", is_shared=True))
        db.commit()

    def start(self, **kwargs):
        kind = "group" if "group_round" in kwargs else "patient"
        body = rec.StartDraft(kind=kind, device_id=self.device, consent_confirmed=True, **kwargs)
        return rec.start_draft(body, self.db, self.user)

    def upload(self, rid):
        data = b"test chunk"
        request = AsyncMock()
        request.body.return_value = data
        asyncio.run(rec.upload_chunk(rid, 0, 0, request, hashlib.sha256(data).hexdigest(),
                                      self.device, "audio/webm", self.db, self.user))

    def finish(self, rid):
        body = rec.EndDraft(expected={0:1}, duration_seconds=8)
        return rec.finish(rid, body, self.device, self.db, self.user)

    @patch.object(rec, "assemble", return_value=("test.mp4", 10, "0"*64))
    def test_sizes(self, assemble):
        db = self.db
        for n in (1, 2, 5, 20):
            with self.subTest(n=n):
                ids = [str(i) for i in reversed(range(n))]
                draft = self.start(task_id="0") if n == 1 else self.start(task_ids=ids)
                rid = draft["id"]
                self.upload(rid)
                self.assertEqual(rec.active_draft(db,self.user)["task_ids"], ids)
                self.assertEqual(self.finish(rid)["task_ids"], ids)
                self.finish(rid)
                self.assertEqual(db.query(Job).filter_by(record_id=rid).count(), 1)
                self.assertEqual(db.query(Task).filter_by(effective_record_id=rid,status="completed").count(), n)
                self.assertEqual(main.followup(rid,db,self.user)["task_ids"], ids)
                with patch.object(asr_worker, "SessionLocal", sessionmaker(db.get_bind())):
                    job_id, record_id = asr_worker.claim()
                    self.assertEqual(record_id, rid)
                    asr_worker.process(asr_worker.MockTranscriber(), job_id, record_id)
                    self.assertIsNone(asr_worker.claim())
                self.assertEqual(db.query(Transcript).filter_by(record_id=rid).count(), 1)
                result = main.followups(search="00000",db=db,user=self.user)
                self.assertEqual(result["total"],1)
                self.assertEqual(result["items"][0]["task_ids"],ids)
                response = main.export_followups(search="00000",assigned_user_id="d",status="completed",db=db,user=self.user)
                row, = list(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"))))
                self.assertEqual(row["患者编号"], "、".join(i.zfill(5) for i in ids))
                self.assertEqual(row["患者姓名"], "、".join("患者"+i for i in ids))
                self.assertEqual(row["转录全文"],"模拟转录：随访录音已归档。")
                db.query(RecordTask).delete()
                db.query(Record).delete()
                db.query(Task).update(dict(status="pending",effective_record_id=None))
                db.commit()
        self.assertEqual(assemble.call_count,4)

    def test_single_source(self):
        db = self.db
        self.assertNotIn("task_id", Record.__table__.columns)
        rid = self.start(task_ids=["0","1"])["id"]
        db.get(RecordTask,(rid,"0")).sort_order = 2
        db.commit()
        for data in (rec.active_draft(db,self.user), main.followup(rid,db,self.user),
                     main.followups(search="00000",db=db,user=self.user)["items"][0]):
            self.assertEqual(data["task_ids"], ["1","0"])
            self.assertEqual(data["task_id"], "1")
        with self.assertRaises(HTTPException):
            main.finalize(rid,main.Finalize(duration_seconds=1),db,self.user)

    def test_legacy_submission(self):
        db = self.db
        body = main.CreateRecord(task_id="0",consent_confirmed=True)
        rid = main.create_followup(body,"test-key",db,self.user)["id"]
        self.assertEqual(main.create_followup(body,"test-key",db,self.user)["id"],rid)
        with self.assertRaises(HTTPException):
            main.create_followup(main.CreateRecord(task_id="1",consent_confirmed=True),"test-key",db,self.user)
        db.get(Record,rid).upload_status = "uploaded"
        db.commit()
        for _ in range(2):
            main.finalize(rid,main.Finalize(duration_seconds=1),db,self.user)
        self.assertEqual(db.query(Job).count(),1)
        self.assertEqual(db.get(Task,"0").effective_record_id,rid)

    def test_legacy_and_permissions(self):
        db = self.db
        result = main.create_followup(main.CreateRecord(task_id="0",consent_confirmed=True),None,db,self.user)
        self.assertEqual(result["task_ids"],["0"])
        rid = self.start(task_ids=["0","1"])["id"]
        self.assertEqual(main.followups(db=db,user=self.user)["total"],2)
        task = db.get(Task,"1")
        task.is_shared = False
        task.assigned_user_id = "other"
        db.commit()
        self.assertEqual(main.followups(db=db,user=self.user)["total"],1)
        with self.assertRaises(HTTPException):
            main.followup(rid,db,self.user)
        with self.assertRaises(HTTPException):
            rec.detail(rid,db,self.user)

    def test_conflict(self):
        rid = self.start(task_ids=["0","1"])["id"]
        self.upload(rid)
        self.db.get(Task,"1").status="completed"
        self.db.commit()
        with self.assertRaises(HTTPException) as error:
            self.finish(rid)
        self.assertIn("00001", error.exception.detail)
        self.assertEqual(self.db.get(Task,"0").status,"pending")
        self.assertEqual(rec.active_draft(self.db,self.user)["id"],rid)
        self.assertEqual(self.db.query(Job).count(),0)

    def test_invalid(self):
        self.db.get(Task,"1").event_id="other"
        self.db.get(Task,"2").is_shared=False
        self.db.commit()
        for ids in ([], ["0","0"], ["0","1"], ["0","2"], ["0","missing"]):
            with self.assertRaises(HTTPException):
                self.start(task_ids=ids)
        self.assertEqual(self.db.query(Record).count(),0)

    def test_migration(self):
        import runpy
        from sqlalchemy import inspect
        versions = Path(__file__).resolve().parents[1] / "alembic/versions"
        links = runpy.run_path(str(versions / "0004_record_tasks.py"))
        drop = runpy.run_path(str(versions / "0005_drop_record_task_id.py"))
        conn = self.db.connection()
        RecordTask.__table__.drop(conn)
        Record.__table__.drop(conn)
        conn.exec_driver_sql("""CREATE TABLE followup_records (
            id VARCHAR(36) PRIMARY KEY, task_id VARCHAR(36) REFERENCES followup_tasks(id),
            kind TEXT, group_round INTEGER, community_id TEXT, draft_state TEXT,
            CONSTRAINT record_kind_fields CHECK ((kind='patient' AND task_id IS NOT NULL AND group_round IS NULL) OR (kind='group' AND task_id IS NULL AND group_round BETWEEN 1 AND 5)))""")
        conn.exec_driver_sql("""INSERT INTO followup_records VALUES
            ('single','0','patient',NULL,'c','finalized'),
            ('draft','1','patient',NULL,'c','draft'),
            ('group',NULL,'group',1,'c','finalized')""")
        with Operations.context(MigrationContext.configure(conn)):
            links["upgrade"]()
            conn.exec_driver_sql("INSERT INTO followup_record_tasks VALUES ('draft','2',1)")
            conn.exec_driver_sql("UPDATE followup_records SET task_id='3' WHERE id='draft'")
            conn.exec_driver_sql("DELETE FROM followup_record_tasks WHERE record_id='single'")
            drop["upgrade"]()
            self.assertNotIn("task_id", [c["name"] for c in inspect(conn).get_columns("followup_records")])
            self.assertEqual(conn.exec_driver_sql(
                "SELECT * FROM followup_record_tasks ORDER BY record_id,sort_order").all(),
                [("draft","1",0),("draft","2",1),("single","0",0)])
            drop["downgrade"]()
            self.assertEqual(conn.exec_driver_sql(
                "SELECT id,task_id FROM followup_records ORDER BY id").all(),
                [("draft","1"),("group",None),("single","0")])
            drop["upgrade"]()

    @patch.object(rec,"assemble",return_value=("group.mp4",10,"0"*64))
    def test_group(self,assemble):
        rid = self.start(group_round=2)["id"]
        self.upload(rid)
        self.assertEqual(self.finish(rid)["patients"],[])
        self.assertEqual(self.db.query(RecordTask).count(),0)
