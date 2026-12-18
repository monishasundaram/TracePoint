from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, Computed, ForeignKey, Index, Integer, String, Text, TIMESTAMP, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, pg_enum, uuid_pk


class FindingStatus(str, enum.Enum):
    draft = "draft"
    under_review = "under_review"
    confirmed = "confirmed"
    rejected = "rejected"
    superseded = "superseded"


class ConfidenceLevel(str, enum.Enum):
    undetermined = "undetermined"
    low = "low"
    medium = "medium"
    high = "high"


class FindingLinkType(str, enum.Enum):
    evidence = "evidence"
    event = "event"
    entity = "entity"
    relationship = "relationship"


class Finding(Base, TimestampMixin):
    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint("investigation_id", "finding_no", name="uq_findings_investigation_finding_no"),
        CheckConstraint("finding_no >= 1", name="finding_no_positive"),
        CheckConstraint("char_length(trim(title)) BETWEEN 3 AND 200", name="finding_title_length"),
        CheckConstraint(
            "status NOT IN ('under_review', 'confirmed') OR confidence <> 'undetermined'",
            name="finding_status_requires_confidence",
        ),
        Index("ix_findings_investigation_created", "investigation_id", "created_at"),
        Index("ix_findings_investigation_status", "investigation_id", "status"),
        Index("ix_findings_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    finding_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(100))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[FindingStatus] = mapped_column(
        pg_enum(FindingStatus, "finding_status"), nullable=False, server_default=text("'draft'")
    )
    confidence: Mapped[ConfidenceLevel] = mapped_column(
        pg_enum(ConfidenceLevel, "confidence_level"), nullable=False,
        server_default=text("'undetermined'")
    )
    limitations: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    author_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    search_vector = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(limitations, ''))",
            persisted=True,
        ),
    )

    @property
    def display_id(self) -> str:
        return f"F-{self.finding_no:04d}"


class FindingLink(Base):
    __tablename__ = "finding_links"
    __table_args__ = (Index("ix_finding_links_finding_id", "finding_id"),)

    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("findings.id", ondelete="CASCADE"), primary_key=True
    )
    link_type: Mapped[FindingLinkType] = mapped_column(
        pg_enum(FindingLinkType, "link_type"), primary_key=True, nullable=False
    )
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    observation: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="report_size_positive"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="report_sha256_format"),
        Index("ix_reports_investigation_generated", "investigation_id", "generated_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    generated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()"), nullable=False
    )
