from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    TIMESTAMP, BigInteger, CheckConstraint, Computed, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, pg_enum, uuid_pk


class EvidenceType(str, enum.Enum):
    pdf = "pdf"
    txt = "txt"
    csv = "csv"
    json = "json"
    jpeg = "jpeg"
    png = "png"


class EvidenceCategory(str, enum.Enum):
    document = "document"
    image = "image"
    log = "log"
    structured_data = "structured_data"
    other = "other"


class EvidenceStatus(str, enum.Enum):
    uploaded = "uploaded"
    queued = "queued"
    processing = "processing"
    processed = "processed"
    failed = "failed"
    unsupported = "unsupported"


class IntegrityStatus(str, enum.Enum):
    unverified = "unverified"
    verified = "verified"
    mismatch = "mismatch"
    missing = "missing"


class JobKind(str, enum.Enum):
    analyze = "analyze"
    reprocess = "reprocess"
    verify_hash = "verify_hash"
    extract_events = "extract_events"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class Presence(str, enum.Enum):
    present = "present"
    absent = "absent"
    unsupported = "unsupported"


class Evidence(Base, TimestampMixin):
    __tablename__ = "evidence"
    __table_args__ = (
        UniqueConstraint(
            "investigation_id", "evidence_no", name="uq_evidence_investigation_id_evidence_no"
        ),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        Index("ix_evidence_investigation_id_sha256", "investigation_id", "sha256"),
        Index("ix_evidence_investigation_id_status", "investigation_id", "status"),
        Index("ix_evidence_investigation_id_detected_type", "investigation_id", "detected_type"),
        Index("ix_evidence_tags", "tags", postgresql_using="gin"),
        Index("ix_evidence_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    evidence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)  # display only
    declared_mime: Mapped[str | None] = mapped_column(Text)
    detected_type: Mapped[EvidenceType] = mapped_column(
        pg_enum(EvidenceType, "evidence_type"), nullable=False
    )
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="RESTRICT")
    )
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    category: Mapped[EvidenceCategory] = mapped_column(
        pg_enum(EvidenceCategory, "evidence_category"),
        nullable=False,
        server_default=text("'other'"),
    )
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'"))
    status: Mapped[EvidenceStatus] = mapped_column(
        pg_enum(EvidenceStatus, "evidence_status"),
        nullable=False,
        server_default=text("'uploaded'"),
    )
    integrity_status: Mapped[IntegrityStatus] = mapped_column(
        pg_enum(IntegrityStatus, "integrity_status"),
        nullable=False,
        server_default=text("'unverified'"),
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    processing_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    search_vector = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(original_filename, '') || ' ' || coalesce(description, ''))",
            persisted=True,
        ),
    )

    @property
    def display_id(self) -> str:
        return f"EV-{self.evidence_no:04d}"


class EvidenceProcessingJob(Base):
    __tablename__ = "evidence_processing_jobs"
    __table_args__ = (
        Index("ix_evidence_processing_jobs_status_queued_at", "status", "queued_at"),
        Index("ix_evidence_processing_jobs_evidence_id", "evidence_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[JobKind] = mapped_column(pg_enum(JobKind, "job_kind"), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        pg_enum(JobStatus, "job_status"), nullable=False, server_default=text("'queued'")
    )
    processor_name: Mapped[str | None] = mapped_column(Text)
    processor_version: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    config_hash: Mapped[str | None] = mapped_column(String(64))
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    locked_by: Mapped[str | None] = mapped_column(Text)
    locked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    queued_at: Mapped[datetime] = mapped_column(
    TIMESTAMP(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


class EvidenceMetadata(Base):
    __tablename__ = "evidence_metadata"
    __table_args__ = (
        UniqueConstraint(
            "job_id", "namespace", "key", name="uq_evidence_metadata_job_id_namespace_key"
        ),
        Index("ix_evidence_metadata_evidence_id_namespace_key", "evidence_id", "namespace", "key"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_processing_jobs.id"), nullable=False
    )
    namespace: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    presence: Mapped[Presence] = mapped_column(
        pg_enum(Presence, "presence"), nullable=False, server_default=text("'present'")
    )
    value: Mapped[Any | None] = mapped_column(JSONB)


class EvidenceChunk(Base):
    __tablename__ = "evidence_chunks"
    __table_args__ = (
        UniqueConstraint("job_id", "chunk_index", name="uq_evidence_chunks_job_id_chunk_index"),
        Index("ix_evidence_chunks_evidence_id", "evidence_id"),
        Index("ix_evidence_chunks_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_processing_jobs.id"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    locator: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    search_vector = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', content)", persisted=True)
    )