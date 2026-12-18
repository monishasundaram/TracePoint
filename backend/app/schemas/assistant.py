from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(None, min_length=1, max_length=200)


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: Question


class SearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Question
    evidence_id: uuid.UUID | None = None
    category: str | None = Field(None, max_length=60)
    record_types: list[Literal["evidence_chunk", "event", "note"]] = Field(
        default_factory=lambda: ["evidence_chunk", "event", "note"]
    )
    limit: int = Field(10, ge=1, le=30)


class CitationOut(BaseModel):
    ref: str
    record_type: str
    record_id: uuid.UUID
    locator: dict[str, Any] | None = None


class SectionItem(BaseModel):
    text: str
    refs: list[str] = Field(default_factory=list)


class AssistantSections(BaseModel):
    facts: list[SectionItem] = Field(default_factory=list)
    observations: list[SectionItem] = Field(default_factory=list)
    hypotheses: list[SectionItem] = Field(default_factory=list)
    recommendations: list[SectionItem] = Field(default_factory=list)
    insufficient_evidence: list[SectionItem] = Field(default_factory=list)


class ValidationOut(BaseModel):
    dropped_refs: list[str] = Field(default_factory=list)
    downgraded: int = 0
    blocked_phrases: list[str] = Field(default_factory=list)


class AssistantMessageOut(BaseModel):
    id: uuid.UUID
    mode: Literal["deterministic", "search_only", "llm"]
    content: str
    sections: AssistantSections
    citations: list[CitationOut]
    validation: ValidationOut
    disclaimer: str = "AI-assisted analysis — not forensic proof."
    created_at: datetime


class ConversationMessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    mode: Literal["deterministic", "search_only", "llm"] | None = None
    sections: AssistantSections | None = None
    citations: list[CitationOut] = Field(default_factory=list)
    validation: ValidationOut | None = None
    disclaimer: str | None = None
    created_at: datetime


class ConversationOut(BaseModel):
    id: uuid.UUID
    investigation_id: uuid.UUID
    user_id: uuid.UUID
    title: str | None
    created_at: datetime


class ConversationListOut(BaseModel):
    items: list[ConversationOut]


class ConversationDetailOut(ConversationOut):
    messages: list[ConversationMessageOut]


class SearchResult(BaseModel):
    ref: str
    record_type: str
    record_id: uuid.UUID
    locator: dict[str, Any] | None = None
    excerpt: str
    score: float


class SearchOut(BaseModel):
    query: str
    items: list[SearchResult]
    disclaimer: str = "AI-assisted analysis — not forensic proof."


class AssistantStatusOut(BaseModel):
    provider: str
    configured: bool
    mode: Literal["llm", "search_only"]


class ReportDraftOut(AssistantMessageOut):
    conversation_id: uuid.UUID
    title: str
