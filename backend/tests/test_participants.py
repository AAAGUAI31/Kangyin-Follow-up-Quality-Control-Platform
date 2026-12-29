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
from app.models import Community, User, Event, Patient, Task, Record, RecordTask, Job, Transcript, PatientCommunity, TaskDoctor, now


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
            db.add(Patient(id=str(i), patient_code=f"{i:05}", name=f"患者{i}"))
            db.add(PatientCommunity(patient_id=str(i),community_id="c"))
            db.add(Task(id=str(i), community_id="c", patient_id=str(i), event_id="e", is_shared=True))
        db.commit()

    def start(self, **kwargs):
        kind = "group" if "group_round" in kwargs else "patient"
        body = rec.StartDraft(kind=kind, device_id=self.device, consent_confirmed=True, **kwargs)
        return rec.start_draft(body, self.db, self.user)

    def upload(self, rid):
        data = b"test chunk"
        async def stream():
            yield data[:4]
            yield data[4:]
        request = AsyncMock()
        request.stream = stream
        body = asyncio.run(rec.read_chunk(request))
        rec.upload_chunk(rid, 0, 0, body, hashlib.sha256(data).hexdigest(),
                         self.device, "audio/webm", self.db, self.user)

    def finish(self, rid):
        body = rec.EndDraft(expected={0:1}, duration_seconds=8)
        return rec.finish(rid, body, self.device, self.db, self.user)

    @patch.object(rec, "assemble", return_value=("test.mp4", 10, "0"*64))
    def test_sizes(self, assemble):
        db = self.db
        for n in (1, 2, 3):
            with self.subTest(n=n):
                ids = [str(i) for i in reversed(range(n))]
                draft = self.start(task_id="0") if n == 1 else self.start(task_ids=ids)
                rid = draft["id"]
                self.upload(rid)
                self.assertEqual(rec.active_draft(db,self.user)["task_ids"], ids)
                self.assertEqual(self.finish(rid)["task_ids"], ids)
                self.finish(rid)
                self.assertEqual(db.query(Job).filter_by(record_id=rid).count(), 1)
                self.assertEqual(main.summary(db=db,user=self.user)["in_progress"], n)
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
                response = main.export_followups(search="00000",assigned_user_id="d",status="in_progress",db=db,user=self.user)
                row, = list(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"))))
                self.assertEqual(row["患者编号"], "、".join(i.zfill(5) for i in ids))
                self.assertEqual(row["患者姓名"], "、".join("患者"+i for i in ids))
                self.assertEqual(row["转录全文"],"模拟转录：随访录音已归档。")
                db.query(RecordTask).delete()
                db.query(Record).delete()
                db.commit()
        self.assertEqual(assemble.call_count,3)

    def test_max_three(self):
        for n in (4, 20):
            with self.assertRaises(HTTPException) as error:
                self.start(task_ids=[str(i) for i in range(n)])
            self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(self.db.query(Record).count(), 0)

    def test_import_audio(self):
        import subprocess
        for ext, mime in (("mp3", "mpeg"), ("m4a", "mp4"), ("wav", "wav"), ("webm", "webm"), ("ogg", "ogg"), ("aac", "aac"), ("flac", "flac")):
            with self.subTest(ext=ext), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / ("test." + ext)
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1.5", str(path)], check=True)
                data = path.read_bytes()
                rid = self.start(task_ids=["0", "1", "2"])["id"]
                for i, part in enumerate((data[:128], data[128:])):
                    rec.upload_chunk(rid, 0, i, part, hashlib.sha256(part).hexdigest(),
                                     self.device, "audio/"+mime, self.db, self.user)
                body = rec.EndDraft(expected={0:2}, duration_seconds=1)
                result = rec.finish(rid, body, self.device, self.db, self.user)
                self.assertEqual(result["duration_seconds"], 2)
                self.assertEqual(self.db.query(Job).filter_by(record_id=rid).count(), 1)
                self.db.query(RecordTask).delete()
                self.db.query(Record).delete()
                self.db.commit()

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
        self.assertEqual(main.tasks(db=db,user=self.user)[0]["completed_visits"],1)

    def test_legacy_and_permissions(self):
        db = self.db
        result = main.create_followup(main.CreateRecord(task_id="0",consent_confirmed=True),None,db,self.user)
        self.assertEqual(result["task_ids"],["0"])
        rid = self.start(task_ids=["0","1"])["id"]
        self.assertEqual(main.followups(db=db,user=self.user)["total"],2)
        task = db.get(Task,"1")
        task.is_shared = False
        db.add(TaskDoctor(task_id=task.id,user_id="other"))
        db.commit()
        self.assertEqual(main.followups(db=db,user=self.user)["total"],1)
        with self.assertRaises(HTTPException):
            main.followup(rid,db,self.user)
        with self.assertRaises(HTTPException):
            rec.detail(rid,db,self.user)

    def history(self, tid, n, doctor="d"):
        for _ in range(n):
            r = Record(staff_id=doctor,created_by=doctor,consent_recorded_at=now(),completed_at=now(),
                       draft_state="finalized",upload_status="uploaded",duration_seconds=12)
            self.db.add(r)
            self.db.flush()
            self.db.add(RecordTask(record_id=r.id,task_id=tid,sort_order=0))
        self.db.commit()

    def add_doctor(self, name, site):
        doctor = User(id=name, community_id=site, role="staff", display_name=name, username=name,password_hash="")
        self.db.add(doctor)
        self.db.commit()
        return doctor

    def import_rows(self, rows, event="e"):
        upload=AsyncMock()
        upload.read.return_value=("community_code,patient_code,patient_name,doctor_username,sex\n"+rows).encode()
        return asyncio.run(main.import_tasks(event,upload,self.db,self.user))

    def test_global_identity(self):
        db = self.db
        db.add_all([Event(id="e2",name="活动2"),Community(id="b",name="B",code="b"),
                    Community(id="a",name="A",code="a")])
        doctors=[self.add_doctor(f"d{i}",site) for i,site in enumerate("aabbcc")]
        admin=User(id="admin",role="admin")
        data="".join(f"{d.community_id},00077,同一人,{d.id},女\n" for d in doctors)
        result=self.import_rows(data)
        self.assertEqual((result["created_patients"],result["created_tasks"],result["new_assignments"]),(1,3,6))
        self.assertEqual(self.import_rows(data)["skipped_tasks"],6)
        self.import_rows("c,00077,同一人,d5,女\n","e2")
        for i,d in enumerate(doctors):
            event="e2" if i==5 else "e"
            row,=[t for t in main.tasks(event_id=event,db=db,user=d) if t["patient_code"]=="00077"]
            self.assertEqual(row["completed_visits"],i)
            self.assertEqual(row["remaining_visits"],6-i)
            created=main.create_followup(main.CreateRecord(task_id=row["id"],consent_confirmed=True),None,db,d)
            rid=created["id"]
            db.get(Record,rid).upload_status="uploaded"
            db.commit()
            main.finalize(rid,main.Finalize(duration_seconds=30),db,d)
            if i==0:
                with self.assertRaises(HTTPException):
                    main.followup(rid,db,doctors[1])
        for d in doctors:
            rows=[t for t in main.tasks(db=db,user=d) if t["patient_code"]=="00077"]
            self.assertTrue(all(t["completed_visits"]==6 for t in rows))
            with self.assertRaises(HTTPException) as problem:
                rec.start_draft(rec.StartDraft(kind="patient",task_ids=[rows[0]["id"]],
                    consent_confirmed=True,device_id=self.device),db,d)
            self.assertEqual(problem.exception.status_code,409)
        self.assertEqual(main.summary(db=db,user=admin)["total"],21)
        self.assertEqual(main.summary(event_id="e2",db=db,user=admin)["completed_visits"],6)
        self.assertEqual(main.summary(community_id="b",db=db,user=admin)["completed"],1)
        self.assertEqual(len(main.tasks(assigned_user_id="d0",db=db,user=admin)),1)
        history=main.visit_history(db,admin)
        self.assertEqual([v["staff_id"] for v in history],[d.id for d in doctors])
        self.assertEqual(len(set(v["community_id"] for v in history)),3)
        with self.assertRaises(HTTPException):
            self.import_rows("b,00077,同一人,d2,男\n")
        db.rollback()
        with self.assertRaises(HTTPException):
            self.import_rows("a,00077,不同姓名,d0,女\n")

    @patch.object(rec,"assemble",return_value=("joint.mp4",10,"0"*64))
    def test_independent_visit_numbers(self,assemble):
        for i,n in enumerate([2,4,5]):
            self.history(str(i),n)
        rid=self.start(task_ids=["0","1","2"])["id"]
        self.upload(rid)
        self.finish(rid)
        self.db.query(Job).update(dict(status="failed"))
        self.db.commit()
        self.assertEqual([t["completed_visits"] for t in main.tasks(db=self.db,user=self.user)[:3]],[3,5,6])
        self.assertEqual(main.summary(db=self.db,user=self.user)["completed_visits"],14)
        self.assertEqual(len([r for r in main.visit_history(self.db,self.user) if r["id"]==rid]),3)
        self.history("2",2)
        self.assertEqual(main.summary(db=self.db,user=self.user)["completed_visits"],14)

    @patch.object(rec,"assemble",return_value=("last.mp4",10,"0"*64))
    def test_two_open_drafts_compete_for_last_visit(self,assemble):
        self.history("0",5)
        original=self.user
        first=self.start(task_id="0")["id"]
        self.upload(first)
        self.user=self.add_doctor("other","c")
        second=self.start(task_ids=["0","1"])["id"]
        self.upload(second)
        other=self.user
        self.user=original
        self.finish(first)
        self.user=other
        with self.assertRaises(HTTPException) as error:
            self.finish(second)
        self.assertEqual(error.exception.status_code,409)
        self.assertEqual(rec.active_draft(self.db,other)["id"],second)
        self.assertEqual(main.summary(db=self.db,user=other)["completed_visits"],6)
        self.assertEqual(assemble.call_count,1)

    def test_conflict(self):
        rid = self.start(task_ids=["0","1"])["id"]
        self.upload(rid)
        self.history("1",6)
        self.db.commit()
        with self.assertRaises(HTTPException) as error:
            self.finish(rid)
        self.assertIn("00001", error.exception.detail)
        self.assertEqual(main.tasks(db=self.db,user=self.user)[0]["completed_visits"],0)
        self.assertEqual(rec.active_draft(self.db,self.user)["id"],rid)
        self.assertEqual(self.db.query(Job).count(),0)

    def test_invalid(self):
        self.db.get(Task,"1").event_id="other"
        self.db.get(Task,"2").is_shared=False
        self.db.commit()
        for ids in (None, [], ["0","0"], ["0","1"], ["0","2"], ["0","missing"]):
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
