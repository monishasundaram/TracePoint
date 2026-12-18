from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator,
)

from app.models.event import Event, EventAnnotation, EventOrigin, TimestampStatus, TzBasis
from app.schemas.analysis import JobOut
from app.utils.tz import is_valid_timezone

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class EventOut(BaseModel):
    id: uuid.UUID
    investigation_id: uuid.UUID
    event_no: int
    display_id: str
    origin: EventOrigin
    occurred_at_utc: datetime | None
    timestamp_status: TimestampStatus
    original_timestamp_text: str | None
    original_tz: str | None
    tz_basis: TzBasis
    precision: str
    timestamp_note: str | None
    title: str
    description: str
    category: str | None
    evidence_id: uuid.UUID | None
    evidence_display_id: str | None
    group_key: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, e: Event, evidence_no: int | None) -> "EventOut":
        return cls(
            id=e.id, investigation_id=e.investigation_id, event_no=e.event_no, display_id=e.display_id,
            origin=e.origin, occurred_at_utc=e.occurred_at_utc, timestamp_status=e.timestamp_status,
            original_timestamp_text=e.original_timestamp_text, original_tz=e.original_tz,
            tz_basis=e.tz_basis, precision=e.precision, timestamp_note=e.timestamp_note,
            title=e.title, description=e.description, category=e.category, evidence_id=e.evidence_id,
            evidence_display_id=f"EV-{evidence_no:04d}" if evidence_no is not None else None,
            group_key=e.group_key, created_by=e.created_by, created_at=e.created_at,
            updated_at=e.updated_at,
        )


class AnnotationOut(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    author_id: uuid.UUID
    author_name: str | None
    body: str
    created_at: datetime

    @classmethod
    def from_row(cls, a: EventAnnotation, author_name: str | None) -> "AnnotationOut":
        return cls(id=a.id, event_id=a.event_id, author_id=a.author_id, author_name=author_name,
                   body=a.body, created_at=a.created_at)


class EventDetailOut(EventOut):
    source_locator: dict[str, Any] | None
    raw_record: Any = None
    inferred_from: dict[str, Any] | None
    evidence_filename: str | None
    annotations: list[AnnotationOut]


class EventPage(BaseModel):
    items: list[EventOut]
    total: int
    page: int
    page_size: int
    undated_total: int | None = None  # only when include_undated=true
    undated: list[EventOut] | None = None  # first 100 events that cannot be placed on the timeline


class ManualEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    description: str = Field("", max_length=5000)
    category: str | None = Field(None, max_length=60)
    occurred_at: str = Field(min_length=1, max_length=64)
    timezone: str | None = Field(None, max_length=64)
    date_order: Literal["dmy", "mdy"] | None = None
    evidence_id: uuid.UUID | None = None

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not is_valid_timezone(v):
            raise ValueError("unknown time zone; use 'UTC', an IANA name such as 'Asia/Kolkata', or an offset such as '+05:30'")
        return v

    @field_validator("category")
    @classmethod
    def _category(cls, v: str | None) -> str | None:
        return (v.strip() or None) if v is not None else None


class ManualEventUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    description: str | None = Field(None, max_length=5000)
    category: str | None = Field(None, max_length=60)
    occurred_at: str | None = Field(None, min_length=1, max_length=64)
    timezone: str | None = Field(None, max_length=64)
    date_order: Literal["dmy", "mdy"] | None = None

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not is_valid_timezone(v):
            raise ValueError("unknown time zone; use 'UTC', an IANA name such as 'Asia/Kolkata', or an offset such as '+05:30'")
        return v

    @model_validator(mode="after")
    def _time_fields_travel_together(self) -> "ManualEventUpdate":
        if self.occurred_at is None and (self.timezone is not None or self.date_order is not None):
            raise ValueError("occurred_at is required when timezone or date_order is given")
        return self


class AnnotationIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class ExtractOut(BaseModel):
    job: JobOut
    created: int
    updated: int
    removed: int
    status_counts: dict[str, int]
    warnings: list[str]
    truncated: bool


class CompareSourceOut(BaseModel):
    evidence_id: uuid.UUID
    evidence_display_id: str
    filename: str
    total: int
    dated: int
    undated: int
    first: datetime | None
    last: datetime | None
    assumed_tz_events: int


class CompareOut(BaseModel):
    sources: list[CompareSourceOut]
    overlap_start: datetime | None
    overlap_end: datetime | None
    events_in_overlap: dict[str, int]  # by evidence id
    merged: list[EventOut]
    merged_truncated: bool
    notes: list[str]


class AnomalyOut(BaseModel):
    rule_id: str
    title: str
    severity: Literal["info", "warning"]
    description: str
    evidence_id: uuid.UUID | None
    evidence_display_id: str | None
    event_ids: list[uuid.UUID]
    event_display_ids: list[str]
    details: dict[str, Any]
    notice: str


class AnomaliesOut(BaseModel):
    checked_at: datetime
    notice: str
    parameters: dict[str, Any]
    events_examined: int
    truncated: bool
    anomalies: list[AnomalyOut]
