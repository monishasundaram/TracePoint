from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.models import (
    AuditLog, Investigation, InvestigationMember, InvestigationStatus, MemberRole,
)

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
MAX_TAGS = 20
MAX_TAG_LEN = 40


def normalize_tags(value: list[str] | None) -> list[str] | None:
    if value is None:
        return None
    seen: list[str] = []
    for raw in value:
        tag = raw.strip().lower()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise ValueError(f"tags must be at most {MAX_TAG_LEN} characters")
        if tag not in seen:
            seen.append(tag)
    if len(seen) > MAX_TAGS:
        raise ValueError(f"at most {MAX_TAGS} tags are allowed")
    return seen


class InvestigationCreate(BaseModel):
    title: Title
    description: str = Field("", max_length=20000)
    tags: list[str] = Field(default_factory=list)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return normalize_tags(v) or []


class InvestigationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title | None = None
    description: str | None = Field(None, max_length=20000)
    tags: list[str] | None = None
    status: InvestigationStatus | None = None

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return normalize_tags(v)


class InvestigationOut(BaseModel):
    id: uuid.UUID
    case_number: str
    title: str
    description: str
    status: InvestigationStatus
    tags: list[str]
    is_synthetic: bool
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    my_role: MemberRole

    @classmethod
    def from_model(cls, inv: Investigation, my_role: MemberRole) -> "InvestigationOut":
        return cls(
            id=inv.id, case_number=inv.case_number, title=inv.title, description=inv.description,
            status=inv.status, tags=list(inv.tags), is_synthetic=inv.is_synthetic,
            created_by=inv.created_by, created_at=inv.created_at, updated_at=inv.updated_at,
            archived_at=inv.archived_at, my_role=my_role,
        )


class InvestigationDetail(InvestigationOut):
    member_count: int


class MemberAdd(BaseModel):
    user_id: uuid.UUID
    member_role: MemberRole = MemberRole.member


class MemberRoleUpdate(BaseModel):
    member_role: MemberRole


class MemberOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    email: str
    member_role: MemberRole
    added_at: datetime

    @classmethod
    def from_member(cls, m: InvestigationMember) -> "MemberOut":
        return cls(
            user_id=m.user_id, display_name=m.user.display_name, email=m.user.email,
            member_role=m.member_role, added_at=m.added_at,
        )


class NoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    pinned: bool = False


class NoteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str | None = Field(None, min_length=1, max_length=20000)
    pinned: bool | None = None


class NoteOut(BaseModel):
    id: uuid.UUID
    investigation_id: uuid.UUID
    author_id: uuid.UUID
    author_name: str
    body: str
    pinned: bool
    created_at: datetime
    updated_at: datetime


class AuditEntryOut(BaseModel):
    seq: int
    action: str
    actor_id: uuid.UUID | None
    actor_name: str | None
    target_type: str | None
    target_id: uuid.UUID | None
    details: dict[str, Any]
    occurred_at: datetime
    prev_hash: str
    entry_hash: str

    @classmethod
    def from_row(cls, e: AuditLog, actor_name: str | None) -> "AuditEntryOut":
        return cls(
            seq=e.seq, action=e.action, actor_id=e.actor_id, actor_name=actor_name,
            target_type=e.target_type, target_id=e.target_id, details=e.details,
            occurred_at=e.occurred_at, prev_hash=e.prev_hash, entry_hash=e.entry_hash,
        )


class AdminAuditEntryOut(AuditEntryOut):
    ip: str | None
    user_agent: str | None

    @classmethod
    def from_row(cls, e: AuditLog, actor_name: str | None) -> "AdminAuditEntryOut":
        return cls(
            seq=e.seq, action=e.action, actor_id=e.actor_id, actor_name=actor_name,
            target_type=e.target_type, target_id=e.target_id, details=e.details,
            occurred_at=e.occurred_at, prev_hash=e.prev_hash, entry_hash=e.entry_hash,
            ip=e.ip, user_agent=e.user_agent,
        )


class ChainVerificationOut(BaseModel):
    valid: bool
    entries_checked: int
    head_hash: str | None
    first_invalid_seq: int | None
    reason: str | None