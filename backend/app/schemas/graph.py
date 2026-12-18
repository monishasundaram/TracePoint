from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.graph import EntityType, NodeType, RelationStatus, RelationType


class GraphNodeOut(BaseModel):
    id: str
    record_id: uuid.UUID
    node_type: NodeType
    display_id: str
    label: str
    attributes: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeOut(BaseModel):
    id: str
    source: str
    target: str
    relation_type: RelationType
    basis: Literal["verified", "inferred", "manual"]
    status: RelationStatus
    rule_id: str | None = None
    rationale: str
    confidence: float | None = None
    supporting: dict[str, Any] = Field(default_factory=dict)
    created_by: uuid.UUID | None = None
    reviewed_by: uuid.UUID | None = None


class GraphOut(BaseModel):
    nodes: list[GraphNodeOut]
    edges: list[GraphEdgeOut]


class GraphNodeDetailOut(BaseModel):
    node: GraphNodeOut
    edges: list[GraphEdgeOut]
    source_records: list[GraphNodeOut]


class GraphExpandOut(GraphOut):
    start: str
    hops: int


class GraphNodeMetric(BaseModel):
    id: str
    node_type: NodeType
    label: str
    display_id: str
    degree: int
    betweenness: float


class GraphAnalysisOut(BaseModel):
    node_count: int
    edge_count: int
    component_count: int
    components: list[list[str]]
    clusters: list[list[str]]
    nodes: list[GraphNodeMetric]


class EntityCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: EntityType
    label: str = Field(min_length=1, max_length=200)
    attributes: dict[str, Any] = Field(default_factory=dict, max_length=50)
    source_evidence_id: uuid.UUID | None = None
    is_fictional: bool = False

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("label cannot be blank")
        return value


class EntityOut(BaseModel):
    id: uuid.UUID
    display_id: str
    investigation_id: uuid.UUID
    entity_type: EntityType
    label: str
    normalized_value: str
    attributes: dict[str, Any]
    origin: Literal["extracted", "manual"]
    source_evidence_id: uuid.UUID | None
    is_fictional: bool
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, entity) -> "EntityOut":
        return cls(
            id=entity.id, display_id=entity.display_id, investigation_id=entity.investigation_id,
            entity_type=entity.entity_type, label=entity.label, normalized_value=entity.normalized_value,
            attributes=entity.attributes or {}, origin=entity.origin.value,
            source_evidence_id=entity.source_evidence_id, is_fictional=entity.is_fictional,
            created_by=entity.created_by, created_at=entity.created_at, updated_at=entity.updated_at,
        )


class EntityPage(BaseModel):
    items: list[EntityOut]
    total: int
    page: int
    page_size: int


class ManualRelationshipIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    src_type: NodeType
    src_id: uuid.UUID
    dst_type: NodeType
    dst_id: uuid.UUID
    relation_type: RelationType
    rationale: str = Field(min_length=10, max_length=2000)

    @field_validator("rationale")
    @classmethod
    def _rationale(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 10:
            raise ValueError("provide a meaningful rationale of at least 10 characters")
        return value


class RelationshipReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["accepted", "rejected"]


class RelationshipOut(BaseModel):
    id: uuid.UUID
    investigation_id: uuid.UUID
    src_type: NodeType
    src_id: uuid.UUID
    dst_type: NodeType
    dst_id: uuid.UUID
    relation_type: RelationType
    basis: Literal["verified", "inferred", "manual"]
    status: RelationStatus
    rule_id: str | None
    rationale: str
    confidence: float | None
    supporting: dict[str, Any]
    created_by: uuid.UUID | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row) -> "RelationshipOut":
        return cls(
            id=row.id, investigation_id=row.investigation_id, src_type=row.src_type,
            src_id=row.src_id, dst_type=row.dst_type, dst_id=row.dst_id,
            relation_type=row.relation_type, basis=row.basis.value, status=row.status,
            rule_id=row.rule_id, rationale=row.rationale,
            confidence=float(row.confidence) if row.confidence is not None else None,
            supporting=row.supporting or {}, created_by=row.created_by, reviewed_by=row.reviewed_by,
            reviewed_at=row.reviewed_at, created_at=row.created_at, updated_at=row.updated_at,
        )


class CorrelationOut(BaseModel):
    entities_created: int
    relationships_created: int
    by_rule: dict[str, int]
    truncated: bool
    parameters: dict[str, Any]
