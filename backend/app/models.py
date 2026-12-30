import uuid
from datetime import datetime, timezone
from sqlalchemy import ForeignKeyConstraint, CheckConstraint, String, Integer, DateTime, ForeignKey, Text, JSON, Boolean, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class Community(Base):
    __tablename__ = "communities"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(160))

class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    community_id: Mapped[str | None] = mapped_column(ForeignKey("communities.id"))
    username: Mapped[str] = mapped_column(String(80), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(16))
    password_hash: Mapped[str] = mapped_column(String(256))

class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (UniqueConstraint("patient_code", name="uq_patient_code"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    patient_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(80))
    sex: Mapped[str | None] = mapped_column(String(8))
    age: Mapped[int | None] = mapped_column(Integer)

class PatientCommunity(Base):
    __tablename__ = "patient_communities"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    community_id: Mapped[str] = mapped_column(ForeignKey("communities.id"), primary_key=True)

class Event(Base):
    __tablename__ = "events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(160))
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class Task(Base):
    __tablename__ = "followup_tasks"
    __table_args__ = (
        UniqueConstraint("event_id", "patient_id", "community_id", name="uq_task_scope"),
        ForeignKeyConstraint(["patient_id", "community_id"],
                             ["patient_communities.patient_id", "patient_communities.community_id"],
                             name="fk_task_membership"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey("events.id"))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"))
    community_id: Mapped[str] = mapped_column(ForeignKey("communities.id"))
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

class TaskDoctor(Base):
    __tablename__ = "task_doctors"
    task_id: Mapped[str] = mapped_column(ForeignKey("followup_tasks.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)

class Record(Base):
    __tablename__ = "followup_records"
    __table_args__ = (CheckConstraint(
        "(kind = 'patient' AND group_round IS NULL) OR "
        "(kind = 'group' AND community_id IS NOT NULL AND group_round IS NOT NULL AND group_round BETWEEN 1 AND 5)",
        name="record_kind_fields"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(16), default="patient")
    community_id: Mapped[str | None] = mapped_column(ForeignKey("communities.id"))
    group_round: Mapped[int | None] = mapped_column(Integer)
    draft_state: Mapped[str] = mapped_column(String(16), default="finalized")
    device_id: Mapped[str | None] = mapped_column(String(80))
    staff_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    consent_recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    audio_key: Mapped[str | None] = mapped_column(String(120))
    audio_sha256: Mapped[str | None] = mapped_column(String(64))
    audio_bytes: Mapped[int | None] = mapped_column(Integer)
    audio_mime: Mapped[str | None] = mapped_column(String(100))
    upload_status: Mapped[str] = mapped_column(String(20), default="pending")
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    audio_floor: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    selected_version: Mapped[int | None] = mapped_column(Integer)
    history: Mapped[list | None] = mapped_column(JSON)

class RecordTask(Base):
    __tablename__ = "followup_record_tasks"
    __table_args__ = (UniqueConstraint("record_id", "sort_order"),)
    record_id: Mapped[str] = mapped_column(ForeignKey("followup_records.id", ondelete="CASCADE"), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("followup_tasks.id"), primary_key=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer)

class Job(Base):
    __tablename__ = "transcription_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    record_id: Mapped[str] = mapped_column(ForeignKey("followup_records.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_id: Mapped[str | None] = mapped_column(String(100))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class AudioChunk(Base):
    __tablename__ = "audio_chunks"
    __table_args__ = (UniqueConstraint("record_id", "segment_no", "chunk_no"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    record_id: Mapped[str] = mapped_column(ForeignKey("followup_records.id"))
    segment_no: Mapped[int] = mapped_column(Integer)
    chunk_no: Mapped[int] = mapped_column(Integer)
    audio_key: Mapped[str] = mapped_column(String(180))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    mime: Mapped[str] = mapped_column(String(80))

class Transcript(Base):
    __tablename__ = "transcripts"
    __table_args__ = (UniqueConstraint("record_id", "version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    record_id: Mapped[str] = mapped_column(ForeignKey("followup_records.id"))
    version: Mapped[int] = mapped_column(Integer)
    full_text: Mapped[str] = mapped_column(Text)
    segments: Mapped[list] = mapped_column(JSON)
    model_version: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(16), default="zh")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Audit(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str | None] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[str | None] = mapped_column(String(36))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
