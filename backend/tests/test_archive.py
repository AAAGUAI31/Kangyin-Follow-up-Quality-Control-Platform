from datetime import timedelta
from uuid import uuid4
from unittest import TestCase
from unittest.mock import patch
import subprocess
from fastapi import HTTPException
import test_participants
from app import archive as a, main, remote_asr
from app.models import User, Record, Job, now


class Archive(TestCase):
    setUp = test_participants.JointVisit.setUp

    def test_archive(self):
        db = self.db
        admin = User(id="a", username="admin", role="admin", password_hash="", display_name="管理员")
        db.add(admin)
        db.commit()
        b = a.Edit(kind="group", staff_id="d", community_id="c", actual=now()-timedelta(days=8),
                   group_round=2, consent=True)
        def attach():
            b.batch = uuid4()
            audio = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
                "sine=duration=1","-f","mp3","-"])
            b.hashes = [a.upload(b.batch, 0, audio, admin)["sha256"]]
        attach()
        rid = a.save(b, db, admin)["id"]
        b.rid = rid
        r = db.get(Record,rid)
        self.assertLess(r.completed_at, r.archived_at)
        def action(name, **kw):
            return a.change(rid,a.Action(revision=r.revision,action=name,**kw),db,admin)
        b.kind, b.group_round, b.task_ids = "patient", None, list("0123")
        b.batch, b.hashes, b.revision = None, [], r.revision
        a.save(b, db, admin)
        self.assertEqual(len(main.visit_history(db,admin)),4)
        with self.assertRaises(HTTPException):
            a.save(b,db,admin)
        action("校正",text="manual")
        job = remote_asr.claim(db)
        remote_asr.complete(remote_asr.Result(full_text="auto",segments=[],model="asr"),
                            remote_asr.held(job["id"],job["lease"],db),db)
        self.assertEqual(main.transcript(rid,db,admin)[0]["full_text"],"manual")
        self.assertIn(b"manual", main.export_followups(db=db,user=admin).body)
        action("采用",version=2)
        attach()
        b.revision = r.revision
        a.save(b,db,admin)
        self.assertFalse(main.transcript(rid,db,admin))
        self.assertEqual(len(a.item(rid,db)["versions"]),2)
        job = remote_asr.claim(db)
        action("删除")
        with self.assertRaises(HTTPException):
            remote_asr.held(job["id"],job["lease"],db)
        self.assertFalse(main.visit_history(db,admin))
        self.assertEqual(main.followups(db=db,user=admin)["total"],0)
        self.assertNotIn(rid.encode(),main.export_followups(db=db,user=admin).body)
        action("恢复")
        self.assertEqual(len(main.visit_history(db,admin)),4)
        action("删除")
        action("彻底删除",confirm=rid)
        self.assertIsNone(db.get(Record,rid))
