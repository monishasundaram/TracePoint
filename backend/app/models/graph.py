from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    TIMESTAMP, CheckConstraint, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, pg_enum, uuid_pk
from app.models.event import EventOrigin


class EntityType(str, enum.Enum):
    person = "person"
    device = "device"
    application = "application"
    ip_address = "ip_address"
    account = "account"
    other = "other"


class NodeType(str, enum.Enum):
    evidence = "evidence"
    event = "event"
    entity = "entity"


class RelationType(str, enum.Enum):
    derived_from = "derived_from"
    associated_with = "associated_with"
    created_by = "created_by"
    referenced_by = "referenced_by"
    occurred_before = "occurred_before"
    shares_metadata_with = "shares_metadata_with"
    connected_through_event = "connected_through_event"
    duplicate_of = "duplicate_of"
    mentions = "mentions"


class RelationBasis(str, enum.Enum):
    verified = "verified"
    inferred = "inferred"
    manual = "manual"


class RelationStatus(str, enum.Enum):
    proposed = "proposed"
    accepted = "accepted"
    rejected = "rejected"


class Entity(Base, TimestampMixin):
    __tablename__ = "entities"
    __table_args__ = (
        UniqueConstraint(
            "investigation_id", "entity_type", "normalized_value",
            name="uq_entities_investigation_type_value",
        ),
        CheckConstraint("length(trim(label)) BETWEEN 1 AND 200", name="label_length"),
        CheckConstraint("length(normalized_value) BETWEEN 1 AND 200", name="normalized_length"),
        CheckConstraint("origin <> 'manual' OR created_by IS NOT NULL", name="manual_has_author"),
        CheckConstraint(
            "origin <> 'extracted' OR source_evidence_id IS NOT NULL", name="extracted_has_source"
        ),
        Index("ix_entities_investigation_id_entity_type", "investigation_id", "entity_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    entity_type: Mapped[EntityType] = mapped_column(pg_enum(EntityType, "entity_type"), nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_value: Mapped[str] = mapped_column(String(200), nullable=False)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    origin: Mapped[EventOrigin] = mapped_column(pg_enum(EventOrigin, "event_origin"), nullable=False)
    source_evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="RESTRICT")
    )
    is_fictional: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))

    @property
    def display_id(self) -> str:
        return f"ENT-{str(self.id)[:8].upper()}"


class EvidenceRelationship(Base, TimestampMixin):
    __tablename__ = "evidence_relationships"
    __table_args__ = (
        CheckConstraint("src_id <> dst_id OR src_type <> dst_type", name="not_self_referential"),
        CheckConstraint(
            "basis <> 'inferred' OR (rule_id IS NOT NULL AND confidence IS NOT NULL)",
            name="inferred_has_rule_and_confidence",
        ),
        CheckConstraint("basis <> 'manual' OR created_by IS NOT NULL", name="manual_has_author"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="confidence_range"
        ),
        UniqueConstraint(
            "investigation_id", "src_type", "src_id", "dst_type", "dst_id", "relation_type", "basis",
            name="uq_relationship_investigation_endpoints_type_basis",
        ),
        Index("ix_relationship_investigation_src", "investigation_id", "src_type", "src_id"),
        Index("ix_relationship_investigation_dst", "investigation_id", "dst_type", "dst_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    src_type: Mapped[NodeType] = mapped_column(pg_enum(NodeType, "node_type"), nullable=False)
    src_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    dst_type: Mapped[NodeType] = mapped_column(pg_enum(NodeType, "node_type"), nullable=False)
    dst_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    relation_type: Mapped[RelationType] = mapped_column(pg_enum(RelationType, "relation_type"), nullable=False)
    basis: Mapped[RelationBasis] = mapped_column(pg_enum(RelationBasis, "relation_basis"), nullable=False)
    status: Mapped[RelationStatus] = mapped_column(
        pg_enum(RelationStatus, "relation_status"), nullable=False, server_default=text("'accepted'")
    )
    rule_id: Mapped[str | None] = mapped_column(String(100))
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    supporting: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
