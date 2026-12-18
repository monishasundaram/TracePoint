from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from app.models import ConfidenceLevel, FindingLinkType, FindingStatus


class FindingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=200)
    category: str | None = Field(None, max_length=100)
    summary: str = Field(min_length=1, max_length=20000)
    confidence: ConfidenceLevel = ConfidenceLevel.undetermined
    limitations: str = Field("", max_length=20000)

    @field_validator("title", "summary", "category", "limitations")
    @classmethod
    def _strip_optional_text(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if info.field_name == "title" and len(value) < 3:
            raise ValueError("title must contain at least three non-whitespace characters")
        if info.field_name == "summary" and not value:
            raise ValueError("summary cannot be blank")
        if info.field_name == "category" and not value:
            return None
        return value


class FindingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, min_length=3, max_length=200)
    category: str | None = Field(None, max_length=100)
    summary: str | None = Field(None, min_length=1, max_length=20000)
    confidence: ConfidenceLevel | None = None
    limitations: str | None = Field(None, max_length=20000)

    @field_validator("title", "summary", "category", "limitations")
    @classmethod
    def _strip_optional_text(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if info.field_name == "title" and len(value) < 3:
            raise ValueError("title must contain at least three non-whitespace characters")
        if info.field_name == "summary" and not value:
            raise ValueError("summary cannot be blank")
        if info.field_name == "category" and not value:
            return None
        return value


class FindingLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_type: FindingLinkType
    target_id: uuid.UUID
    observation: str = Field("", max_length=5000)

    @field_validator("observation")
    @classmethod
    def _strip_observation(cls, value: str) -> str:
        return value.strip()


class FindingLinksReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    links: list[FindingLinkIn] = Field(default_factory=list, max_length=100)


class FindingStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: FindingStatus


class FindingLinkOut(BaseModel):
    link_type: FindingLinkType
    target_id: uuid.UUID
    target_label: str
    observation: str


class FindingOut(BaseModel):
    id: uuid.UUID
    finding_no: int
    display_id: str
    investigation_id: uuid.UUID
    title: str
    category: str | None
    summary: str
    status: FindingStatus
    confidence: ConfidenceLevel
    limitations: str
    author_id: uuid.UUID
    author_name: str | None = None
    created_at: datetime
    updated_at: datetime
    link_count: int = 0
    links: list[FindingLinkOut] = Field(default_factory=list)

    @classmethod
    def from_row(
        cls, finding, *, author_name: str | None = None,
        links: list[FindingLinkOut] | None = None, link_count: int | None = None,
    ) -> "FindingOut":
        link_items = links or []
        return cls(
            id=finding.id, finding_no=finding.finding_no, display_id=finding.display_id,
            investigation_id=finding.investigation_id, title=finding.title,
            category=finding.category, summary=finding.summary, status=finding.status,
            confidence=finding.confidence, limitations=finding.limitations,
            author_id=finding.author_id, author_name=author_name,
            created_at=finding.created_at, updated_at=finding.updated_at,
            link_count=len(link_items) if link_count is None else link_count, links=link_items,
        )


class FindingPage(BaseModel):
    items: list[FindingOut]
    total: int
    page: int
    page_size: int


class FindingListItem(BaseModel):
    id: uuid.UUID
    finding_no: int
    display_id: str
    title: str
    category: str | None
    status: FindingStatus
    confidence: ConfidenceLevel
    author_name: str | None
    created_at: datetime
    updated_at: datetime
    link_count: int

    @classmethod
    def from_row(cls, finding, author_name: str | None, link_count: int) -> "FindingListItem":
        return cls(
            id=finding.id, finding_no=finding.finding_no, display_id=finding.display_id,
            title=finding.title, category=finding.category, status=finding.status,
            confidence=finding.confidence, author_name=author_name,
            created_at=finding.created_at, updated_at=finding.updated_at, link_count=link_count,
        )


class FindingListPage(BaseModel):
    items: list[FindingListItem]
    total: int
    page: int
    page_size: int
