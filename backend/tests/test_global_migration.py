import runpy
import unittest
from pathlib import Path
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


class GlobalMigration(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        self.db = engine.connect()
        self.addCleanup(self.db.close)
        self.db.connection.driver_connection.executescript("""
          CREATE TABLE communities (id VARCHAR(36) PRIMARY KEY);
          CREATE TABLE users (id VARCHAR(36) PRIMARY KEY);
          CREATE TABLE patients (id VARCHAR(36) PRIMARY KEY, community_id VARCHAR(36) REFERENCES communities(id),
            patient_code VARCHAR(40), name TEXT, sex TEXT, UNIQUE(community_id,patient_code));
          CREATE TABLE followup_tasks (id VARCHAR(36) PRIMARY KEY, patient_id VARCHAR(36) REFERENCES patients(id),
            event_id VARCHAR(36), assigned_user_id VARCHAR(36) REFERENCES users(id), is_shared BOOLEAN,
            status VARCHAR(20), effective_record_id VARCHAR(36), UNIQUE(event_id,patient_id));
          CREATE TABLE followup_record_tasks (record_id VARCHAR(36), task_id VARCHAR(36) REFERENCES followup_tasks(id));
          INSERT INTO communities VALUES ('a'), ('b');
          INSERT INTO users VALUES ('d'),('d2');
          INSERT INTO patients VALUES ('p1','a','00012','王',NULL), ('p2','b',' 00012 ','王','女');
          INSERT INTO followup_tasks VALUES ('t1','p1','e','d',0,'completed','r1'),
                                            ('t2','p2','e','d2',1,'completed','r2');
          INSERT INTO followup_record_tasks VALUES ('r1','t1'),('r2','t2');
        """)
        self.upgrade = runpy.run_path(str(Path(__file__).resolve().parents[1] /
            "alembic/versions/0006_global_visits.py"))["upgrade"]

    def test_backfill(self):
        with Operations.context(MigrationContext.configure(self.db)):
            self.upgrade()
        self.assertEqual(self.db.execute(text("SELECT patient_code,sex FROM patients")).all(), [("00012","女")])
        self.assertEqual(self.db.execute(text("SELECT * FROM task_doctors")).all(),[("t1","d")])
        self.assertEqual(self.db.execute(text("SELECT patient_id,community_id FROM followup_tasks ORDER BY id")).all(),
                         [("p1","a"),("p1","b")])
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM patient_communities")).scalar(),2)
        self.assertEqual(self.db.exec_driver_sql("PRAGMA foreign_key_check").all(),[])
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM followup_record_tasks")).scalar(),2)
        self.assertNotIn("status", [c["name"] for c in inspect(self.db).get_columns("followup_tasks")])

    def test_conflicting_identity_stops_before_ddl(self):
        self.db.exec_driver_sql("UPDATE patients SET name='李' WHERE id='p2'")
        with Operations.context(MigrationContext.configure(self.db)), self.assertRaisesRegex(RuntimeError,"00012"):
            self.upgrade()
        self.assertNotIn("community_id",[c["name"] for c in inspect(self.db).get_columns("followup_tasks")])
