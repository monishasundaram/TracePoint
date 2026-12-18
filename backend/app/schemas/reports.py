from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ReportSectionId = Literal[
    "case_overview", "executive_summary", "scope_methodology", "evidence_inventory",
    "integrity_status", "processing_history", "timeline", "timeline_quality",
    "entity_index", "relationship_analysis", "findings_register", "finding_provenance",
    "investigator_notes", "custody_history", "audit_and_limitations",
]

ALL_REPORT_SECTIONS: tuple[ReportSectionId, ...] = (
    "case_overview", "executive_summary", "scope_methodology", "evidence_inventory",
    "integrity_status", "processing_history", "timeline", "timeline_quality",
    "entity_index", "relationship_analysis", "findings_register", "finding_provenance",
    "investigator_notes", "custody_history", "audit_and_limitations",
)


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, min_length=3, max_length=200)
    sections: list[ReportSectionId] = Field(default_factory=list, max_length=15)
    date_from: datetime | None = None
    date_to: datetime | None = None

    @field_validator("date_from", "date_to")
    @classmethod
    def _require_explicit_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("date filters must include a timezone offset")
        return value

    @model_validator(mode="after")
    def _validate_range_and_unique_sections(self) -> "ReportCreate":
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must be earlier than or equal to date_to")
        if len(set(self.sections)) != len(self.sections):
            raise ValueError("sections must not contain duplicates")
        if self.title is not None:
            self.title = self.title.strip()
            if not self.title:
                raise ValueError("title cannot be blank")
        return self


class ReportOut(BaseModel):
    id: uuid.UUID
    title: str
    sha256: str
    size_bytes: int
    parameters: dict[str, Any]
    source_snapshot: dict[str, Any]
    generated_at: datetime


class ReportPage(BaseModel):
    items: list[ReportOut]
    total: int
    page: int
    page_size: int
