from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import (
    ChainOfCustody, Evidence, EvidenceCategory, EvidenceStatus, EvidenceType, IntegrityStatus,
)
from app.schemas.investigation import normalize_tags


class EvidenceOut(BaseModel):
    id: uuid.UUID
    investigation_id: uuid.UUID
    evidence_no: int
    display_id: str
    original_filename: str
    detected_type: EvidenceType
    size_bytes: int
    sha256: str
    description: str
    category: EvidenceCategory
    tags: list[str]
    status: EvidenceStatus
    integrity_status: IntegrityStatus
    last_verified_at: datetime | None
    duplicate_of_id: uuid.UUID | None
    uploaded_by: uuid.UUID
    uploaded_by_name: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, ev: Evidence, uploader_name: str | None) -> "EvidenceOut":
        # storage_key and processing_config are deliberately never exposed.
        return cls(
            id=ev.id, investigation_id=ev.investigation_id, evidence_no=ev.evidence_no,
            display_id=ev.display_id, original_filename=ev.original_filename,
            detected_type=ev.detected_type, size_bytes=ev.size_bytes, sha256=ev.sha256,
            description=ev.description, category=ev.category, tags=list(ev.tags),
            status=ev.status, integrity_status=ev.integrity_status,
            last_verified_at=ev.last_verified_at, duplicate_of_id=ev.duplicate_of_id,
            uploaded_by=ev.uploaded_by, uploaded_by_name=uploader_name,
            created_at=ev.created_at, updated_at=ev.updated_at,
        )


class EvidenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str | None = Field(None, max_length=5000)
    tags: list[str] | None = None
    category: EvidenceCategory | None = None

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return normalize_tags(v)


class UploadError(BaseModel):
    code: str
    message: str
    existing_evidence_id: uuid.UUID | None = None


class UploadResult(BaseModel):
    filename: str
    status: Literal["created", "rejected"]
    evidence: EvidenceOut | None = None
    error: UploadError | None = None
    warnings: list[str] = Field(default_factory=list)


class UploadResponse(BaseModel):
    results: list[UploadResult]
    created: int
    rejected: int


class VerifyOut(BaseModel):
    evidence_id: uuid.UUID
    display_id: str
    result: IntegrityStatus
    expected_sha256: str
    actual_sha256: str | None
    expected_size: int
    actual_size: int | None
    verified_at: datetime
    message: str


class CustodyEntryOut(BaseModel):
    seq: int
    action: str
    evidence_id: uuid.UUID | None
    evidence_display_id: str | None
    actor_id: uuid.UUID
    actor_name: str | None
    occurred_at: datetime
    details: dict[str, Any]
    prev_hash: str
    entry_hash: str

    @classmethod
    def from_row(
        cls, e: ChainOfCustody, actor_name: str | None, evidence_no: int | None
    ) -> "CustodyEntryOut":
        return cls(
            seq=e.seq, action=e.action, evidence_id=e.evidence_id,
            evidence_display_id=f"EV-{evidence_no:04d}" if evidence_no is not None else None,
            actor_id=e.actor_id, actor_name=actor_name, occurred_at=e.occurred_at,
            details=e.details, prev_hash=e.prev_hash, entry_hash=e.entry_hash,
        )


class IntegritySummary(BaseModel):
    total: int
    verified: int
    unverified: int
    mismatch: int
    missing: int
    last_verified_at: datetime | None