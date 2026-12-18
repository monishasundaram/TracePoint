from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import EvidenceProcessingJob, EvidenceType, JobKind, JobStatus, Presence
from app.utils.tz import is_valid_timezone


class JobOut(BaseModel):
    id: uuid.UUID
    evidence_id: uuid.UUID
    evidence_display_id: str
    kind: JobKind
    status: JobStatus
    processor_name: str | None
    processor_version: str | None
    attempts: int
    error_code: str | None
    error_message: str | None
    summary: dict[str, Any] | None
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def from_row(cls, j: EvidenceProcessingJob, evidence_no: int) -> "JobOut":
        return cls(
            id=j.id, evidence_id=j.evidence_id, evidence_display_id=f"EV-{evidence_no:04d}",
            kind=j.kind, status=j.status, processor_name=j.processor_name,
            processor_version=j.processor_version, attempts=j.attempts, error_code=j.error_code,
            error_message=j.error_message, summary=j.summary, queued_at=j.queued_at,
            started_at=j.started_at, finished_at=j.finished_at,
        )


class AnalyzeResponse(BaseModel):
    job: JobOut


class VerifyAllResponse(BaseModel):
    queued: int


class MetadataItemOut(BaseModel):
    key: str
    presence: Presence
    value: Any = None


class MetadataResponse(BaseModel):
    evidence_id: uuid.UUID
    display_id: str
    job_id: uuid.UUID | None
    processor: str | None
    analysed_at: datetime | None
    groups: dict[str, list[MetadataItemOut]]


class ChunkOut(BaseModel):
    chunk_index: int
    locator: dict[str, Any]
    content: str


class EventMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_field: str = Field(min_length=1, max_length=200)
    timezone: str | None = Field(None, max_length=64)
    date_order: Literal["dmy", "mdy", "ymd"] | None = None
    epoch_unit: Literal["s", "ms"] | None = None
    assume_year: int | None = Field(None, ge=1900, le=2200)  # supplies the year for syslog-style timestamps
    title_field: str | None = Field(None, max_length=200)
    description_fields: list[str] = Field(default_factory=list, max_length=20)
    record_path: str | None = Field(None, max_length=200)  # JSON only: "/<top-level key>"

    @field_validator("timestamp_field", "title_field")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not is_valid_timezone(v):
            raise ValueError(
                "unknown time zone; use 'UTC', an IANA name such as 'Asia/Kolkata', or an offset such as '+05:30'"
            )
        return v


class MappingOut(BaseModel):
    evidence_id: uuid.UUID
    mapping: EventMapping
    notes: list[str]


class ColumnsResponse(BaseModel):
    evidence_id: uuid.UUID
    detected_type: EvidenceType
    analysed: bool
    mapping_supported: bool
    columns: list[str]
    timestamp_candidates: list[dict[str, Any]]
    record_path_candidates: list[dict[str, Any]]
    current_mapping: dict[str, Any] | None
    notes: list[str]