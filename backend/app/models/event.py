from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    TIMESTAMP, CheckConstraint, Computed, ForeignKey, Index, Integer, String, Text, UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, pg_enum, uuid_pk


class EventOrigin(str, enum.Enum):
    extracted = "extracted"
    manual = "manual"
    inferred = "inferred"


class TimestampStatus(str, enum.Enum):
    parsed = "parsed"
    missing = "missing"
    ambiguous = "ambiguous"
    invalid = "invalid"


class TzBasis(str, enum.Enum):
    explicit_offset = "explicit_offset"
    configured = "configured"
    assumed_utc = "assumed_utc"
    none = "none"


class Event(Base, TimestampMixin):
    """A timeline event. `extracted` events are read-only derived records (identity = evidence +
    position in the file); `manual` events are investigator-entered; `inferred` events are
    produced by named rules (later phases). The original timestamp text and the way the
    time zone was determined are always kept next to the normalised UTC instant."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("investigation_id", "event_no", name="uq_events_investigation_id_event_no"),
        CheckConstraint("event_no >= 1", name="event_no_positive"),
        CheckConstraint(
            "origin <> 'extracted' OR (evidence_id IS NOT NULL AND job_id IS NOT NULL AND source_locator IS NOT NULL)",
            name="extracted_has_source",
        ),
        CheckConstraint("origin <> 'manual' OR created_by IS NOT NULL", name="manual_has_author"),
        CheckConstraint("origin <> 'inferred' OR inferred_from IS NOT NULL", name="inferred_has_basis"),
        CheckConstraint("(timestamp_status = 'parsed') = (occurred_at_utc IS NOT NULL)", name="status_matches_time"),
        Index("ix_events_investigation_id_occurred_at_utc", "investigation_id", "occurred_at_utc"),
        Index("ix_events_investigation_id_evidence_id", "investigation_id", "evidence_id"),
        Index("ix_events_investigation_id_group_key", "investigation_id", "group_key"),
        Index("ix_events_search_vector", "search_vector", postgresql_using="gin"),
        Index(
            "uq_events_investigation_id_dedupe_key", "investigation_id", "dedupe_key", unique=True,
            postgresql_where=text("origin = 'extracted'"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    event_no: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[EventOrigin] = mapped_column(pg_enum(EventOrigin, "event_origin"), nullable=False)
    occurred_at_utc: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    timestamp_status: Mapped[TimestampStatus] = mapped_column(
        pg_enum(TimestampStatus, "timestamp_status"), nullable=False
    )
    original_timestamp_text: Mapped[str | None] = mapped_column(Text)
    original_tz: Mapped[str | None] = mapped_column(Text)
    tz_basis: Mapped[TzBasis] = mapped_column(
        pg_enum(TzBasis, "tz_basis"), nullable=False, server_default=text("'none'")
    )
    precision: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'second'"))
    timestamp_note: Mapped[str | None] = mapped_column(Text)  # why a timestamp is unusable, or a caveat
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    category: Mapped[str | None] = mapped_column(Text)
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="RESTRICT")
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_processing_jobs.id")
    )
    source_locator: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    raw_record: Mapped[Any | None] = mapped_column(JSONB)
    group_key: Mapped[str | None] = mapped_column(Text)
    inferred_from: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    dedupe_key: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    search_vector = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(description, ''))", persisted=True),
    )

    @property
    def display_id(self) -> str:
        return f"EVT-{self.event_no:04d}"


class EventAnnotation(Base):
    __tablename__ = "event_annotations"
    __table_args__ = (Index("ix_event_annotations_event_id_created_at", "event_id", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()"), nullable=False
    )
