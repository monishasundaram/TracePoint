from __future__ import annotations

import hashlib
import ipaddress
import uuid
from collections import Counter
from typing import Any

import networkx as nx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.errors import AppError, conflict, not_found
from app.core.pagination import PageParams
from app.graph_engine.analysis import analyze_graph
from app.graph_engine.builder import build_graph, filter_graph, node_key
from app.graph_engine.export import graph_graphml, graph_json
from app.graph_engine.rules import TimeRecord, extract_structured_entities
from app.intelligence.correlation import (
    shared_entity_proposals, shared_metadata_proposals, time_proximity_proposals,
)
from app.models import (
    Entity, EntityType, Evidence, EvidenceMetadata, EvidenceProcessingJob, EvidenceRelationship,
    Event, EventOrigin, Investigation, InvestigationStatus, JobStatus, NodeType, Presence,
    RelationBasis, RelationStatus, RelationType,
)
from app.models.graph import EntityType as GraphEntityType
from app.services.audit_service import append_audit, investigation_scope
from app.utils.time import utcnow

_NODE_MODELS = {NodeType.evidence: Evidence, NodeType.event: Event, NodeType.entity: Entity}
_MAX_GRAPH_NODES = 10000
_MAX_CORRELATION_PROPOSALS = 2000


def _ensure_mutable(inv: Investigation) -> None:
    if inv.deleted_at is not None:
        raise not_found("Investigation not found")
    if inv.status == InvestigationStatus.archived:
        raise conflict("Investigation is archived; unarchive it first")


def _audit(db: Session, inv_id: uuid.UUID, user_id: uuid.UUID, ctx: RequestContext,
           action: str, target_type: str, target_id: uuid.UUID | None, details: dict[str, Any]) -> None:
    append_audit(
        db, scope=investigation_scope(inv_id), action=action, actor_id=user_id,
        target_type=target_type, target_id=target_id, ip=ctx.ip, user_agent=ctx.user_agent,
        details=details,
    )


def _load_graph(db: Session, inv_id: uuid.UUID, *, include_rejected: bool = False) -> nx.MultiDiGraph:
    evidences = list(db.scalars(select(Evidence).where(Evidence.investigation_id == inv_id)))
    events = list(db.scalars(select(Event).where(Event.investigation_id == inv_id)))
    entities = list(db.scalars(select(Entity).where(Entity.investigation_id == inv_id)))
    relationships = list(db.scalars(
        select(EvidenceRelationship).where(EvidenceRelationship.investigation_id == inv_id)
    ))
    graph = build_graph(evidences, events, entities, relationships, include_rejected=include_rejected)
    if graph.number_of_nodes() > _MAX_GRAPH_NODES:
        raise AppError("GRAPH_TOO_LARGE", f"Graph retrieval is limited to {_MAX_GRAPH_NODES} nodes", 413)
    return graph


def _node_out(key: str, attrs: dict[str, Any]) -> dict[str, Any]:
    excluded = {"id", "node_type", "display_id", "label"}
    return {
        "id": key,
        "record_id": attrs["id"],
        "node_type": attrs["node_type"],
        "display_id": attrs["display_id"],
        "label": attrs["label"],
        "attributes": {name: value for name, value in attrs.items() if name not in excluded},
    }


def _edge_out(src: str, dst: str, attrs: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": attrs["id"], "source": src, "target": dst,
        "relation_type": attrs["relation_type"], "basis": attrs["basis"],
        "status": attrs["status"], "rule_id": attrs.get("rule_id"),
        "rationale": attrs["rationale"], "confidence": attrs.get("confidence"),
        "supporting": attrs.get("supporting") or {},
        "created_by": attrs.get("created_by"), "reviewed_by": attrs.get("reviewed_by"),
    }


def _graph_out(graph: nx.MultiDiGraph) -> dict[str, list[dict[str, Any]]]:
    nodes = [_node_out(key, attrs) for key, attrs in sorted(graph.nodes(data=True))]
    edges = [
        _edge_out(src, dst, attrs)
        for src, dst, _, attrs in sorted(
            graph.edges(keys=True, data=True), key=lambda item: (item[0], item[1], str(item[2]))
        )
    ]
    return {"nodes": nodes, "edges": edges}


def get_graph(
    db: Session, inv_id: uuid.UUID, *, node_types: list[NodeType] | None = None,
    bases: list[RelationBasis] | None = None, relation_types: list[RelationType] | None = None,
    q: str | None = None, include_rejected: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    graph = _load_graph(db, inv_id, include_rejected=include_rejected)
    result = filter_graph(
        graph, node_types=[v.value for v in node_types or []] or None,
        bases=[v.value for v in bases or []] or None,
        relation_types=[v.value for v in relation_types or []] or None,
        q=q, include_rejected=include_rejected,
    )
    return _graph_out(result)


def get_node_detail(db: Session, inv_id: uuid.UUID, kind: NodeType, record_id: uuid.UUID) -> dict[str, Any]:
    graph = _load_graph(db, inv_id)
    key = node_key(kind.value, record_id)
    if key not in graph:
        raise not_found("Graph node not found")
    edge_rows: list[dict[str, Any]] = []
    related: set[str] = set()
    for src, dst, _, attrs in graph.edges(keys=True, data=True):
        if src == key or dst == key:
            edge_rows.append(_edge_out(src, dst, attrs))
            related.add(dst if src == key else src)
    sources = [
        _node_out(other, graph.nodes[other]) for other in sorted(related)
        if graph.nodes[other].get("node_type") in {"evidence", "event"}
    ]
    edge_rows.sort(key=lambda row: (row["source"], row["target"], row["id"]))
    return {"node": _node_out(key, graph.nodes[key]), "edges": edge_rows, "source_records": sources}


def expand_graph(db: Session, inv_id: uuid.UUID, node: str, hops: int) -> dict[str, Any]:
    if not 1 <= hops <= 3:
        raise AppError("VALIDATION_ERROR", "hops must be between 1 and 3", 422)
    try:
        kind_text, id_text = node.split(":", 1)
        key = node_key(NodeType(kind_text).value, uuid.UUID(id_text))
    except (ValueError, AttributeError):
        raise AppError("VALIDATION_ERROR", "node must have the form type:uuid", 422)
    graph = _load_graph(db, inv_id)
    if key not in graph:
        raise not_found("Graph node not found")
    distances = nx.single_source_shortest_path_length(graph.to_undirected(), key, cutoff=hops)
    subgraph = graph.subgraph(distances.keys()).copy()
    return {**_graph_out(subgraph), "start": key, "hops": hops}


def graph_analysis(db: Session, inv_id: uuid.UUID) -> dict[str, Any]:
    graph = _load_graph(db, inv_id)
    try:
        return analyze_graph(graph)
    except ValueError as exc:
        raise AppError("GRAPH_TOO_LARGE", str(exc), 413) from exc


def list_entities(
    db: Session, inv_id: uuid.UUID, params: PageParams, *,
    entity_type: EntityType | None = None, q: str | None = None,
) -> tuple[list[Entity], int]:
    filters = [Entity.investigation_id == inv_id]
    if entity_type is not None:
        filters.append(Entity.entity_type == entity_type)
    if q and q.strip():
        term = q.casefold().strip()
        filters.append(func.strpos(func.lower(Entity.label), term) > 0)
    stmt = select(Entity).where(*filters).order_by(
        Entity.entity_type, Entity.normalized_value, Entity.id
    )
    total = db.scalar(select(func.count()).select_from(Entity).where(*filters)) or 0
    rows = list(db.scalars(stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)))
    return rows, total


def create_entity(db: Session, access, body, ctx: RequestContext) -> Entity:
    inv_id = access.investigation.id
    inv = db.execute(
        select(Investigation).where(Investigation.id == inv_id).with_for_update()
    ).scalar_one()
    _ensure_mutable(inv)
    if body.source_evidence_id is not None:
        exists = db.scalar(select(Evidence.id).where(
            Evidence.id == body.source_evidence_id, Evidence.investigation_id == inv_id
        ))
        if exists is None:
            raise not_found("Source evidence not found")
    label = " ".join(body.label.split())
    normalized = label.casefold()
    if body.entity_type == EntityType.ip_address:
        try:
            normalized = ipaddress.ip_address(label).compressed.casefold()
        except ValueError as exc:
            raise AppError("VALIDATION_ERROR", "IP address entities must contain a valid IP address", 422) from exc
        label = normalized
    existing = db.scalar(select(Entity).where(
        Entity.investigation_id == inv_id,
        Entity.entity_type == body.entity_type,
        Entity.normalized_value == normalized,
    ))
    if existing is not None:
        raise conflict("An entity with this type and value already exists in this investigation")
    entity = Entity(
        investigation_id=inv_id, entity_type=body.entity_type, label=label,
        normalized_value=normalized, attributes=body.attributes, origin=EventOrigin.manual,
        source_evidence_id=body.source_evidence_id, is_fictional=body.is_fictional,
        created_by=access.user.id,
    )
    db.add(entity)
    db.flush()
    _audit(db, inv_id, access.user.id, ctx, "ENTITY_CREATED", "entity", entity.id,
           {"entity_type": entity.entity_type.value, "label_sha256": hashlib.sha256(label.encode()).hexdigest()})
    db.commit()
    db.refresh(entity)
    return entity


def _validate_endpoint(db: Session, inv_id: uuid.UUID, kind: NodeType, record_id: uuid.UUID) -> None:
    model = _NODE_MODELS[kind]
    exists = db.scalar(select(model.id).where(model.id == record_id, model.investigation_id == inv_id))
    if exists is None:
        raise not_found(f"Relationship {kind.value} endpoint not found in this investigation")


def create_relationship(db: Session, access, body, ctx: RequestContext) -> EvidenceRelationship:
    inv_id = access.investigation.id
    inv = db.execute(
        select(Investigation).where(Investigation.id == inv_id).with_for_update()
    ).scalar_one()
    _ensure_mutable(inv)
    _validate_endpoint(db, inv_id, body.src_type, body.src_id)
    _validate_endpoint(db, inv_id, body.dst_type, body.dst_id)
    if body.src_type == body.dst_type and body.src_id == body.dst_id:
        raise AppError("VALIDATION_ERROR", "A relationship cannot connect a node to itself", 422)
    exists = db.scalar(select(EvidenceRelationship.id).where(
        EvidenceRelationship.investigation_id == inv_id,
        EvidenceRelationship.src_type == body.src_type, EvidenceRelationship.src_id == body.src_id,
        EvidenceRelationship.dst_type == body.dst_type, EvidenceRelationship.dst_id == body.dst_id,
        EvidenceRelationship.relation_type == body.relation_type,
        EvidenceRelationship.basis == RelationBasis.manual,
    ))
    if exists is not None:
        raise conflict("This manual relationship already exists")
    row = EvidenceRelationship(
        investigation_id=inv_id, src_type=body.src_type, src_id=body.src_id,
        dst_type=body.dst_type, dst_id=body.dst_id, relation_type=body.relation_type,
        basis=RelationBasis.manual, status=RelationStatus.accepted,
        rationale=body.rationale, created_by=access.user.id,
    )
    db.add(row)
    db.flush()
    _audit(db, inv_id, access.user.id, ctx, "RELATIONSHIP_CREATED", "relationship", row.id,
           {"src_type": row.src_type.value, "src_id": str(row.src_id),
            "dst_type": row.dst_type.value, "dst_id": str(row.dst_id),
            "relation_type": row.relation_type.value, "basis": row.basis.value})
    db.commit()
    db.refresh(row)
    return row


def review_relationship(db: Session, access, relationship_id: uuid.UUID, status: RelationStatus,
                        ctx: RequestContext) -> EvidenceRelationship:
    inv_id = access.investigation.id
    inv = db.execute(
        select(Investigation).where(Investigation.id == inv_id).with_for_update()
    ).scalar_one()
    _ensure_mutable(inv)
    row = db.scalar(select(EvidenceRelationship).where(
        EvidenceRelationship.id == relationship_id,
        EvidenceRelationship.investigation_id == inv_id,
    ).with_for_update())
    if row is None:
        raise not_found("Relationship not found")
    if row.basis != RelationBasis.inferred or row.status != RelationStatus.proposed:
        raise conflict("Only proposed inferred relationships can be reviewed")
    if status not in (RelationStatus.accepted, RelationStatus.rejected):
        raise AppError("VALIDATION_ERROR", "Review status must be accepted or rejected", 422)
    row.status = status
    row.reviewed_by = access.user.id
    row.reviewed_at = utcnow()
    db.flush()
    _audit(db, inv_id, access.user.id, ctx, "RELATIONSHIP_REVIEWED", "relationship", row.id,
           {"status": status.value, "basis": row.basis.value})
    db.commit()
    db.refresh(row)
    return row


def _latest_metadata(db: Session, inv_id: uuid.UUID) -> list[tuple[EvidenceMetadata, uuid.UUID]]:
    rows = db.execute(
        select(EvidenceMetadata, EvidenceProcessingJob.finished_at, EvidenceProcessingJob.id)
        .join(EvidenceProcessingJob, EvidenceProcessingJob.id == EvidenceMetadata.job_id)
        .join(Evidence, Evidence.id == EvidenceMetadata.evidence_id)
        .where(Evidence.investigation_id == inv_id, EvidenceProcessingJob.status == JobStatus.succeeded,
               EvidenceMetadata.presence == Presence.present)
        .order_by(EvidenceMetadata.evidence_id, EvidenceProcessingJob.finished_at.desc().nullslast(),
                  EvidenceProcessingJob.id.desc())
    ).all()
    latest: dict[uuid.UUID, uuid.UUID] = {}
    for meta, _, job_id in rows:
        latest.setdefault(meta.evidence_id, job_id)
    return [(meta, job_id) for meta, _, job_id in rows if latest.get(meta.evidence_id) == job_id]


def correlate(db: Session, access, ctx: RequestContext, *, window_seconds: int = 120) -> dict[str, Any]:
    inv_id = access.investigation.id
    inv = db.execute(
        select(Investigation).where(Investigation.id == inv_id).with_for_update()
    ).scalar_one()
    _ensure_mutable(inv)
    evidence_rows = list(db.scalars(select(Evidence).where(Evidence.investigation_id == inv_id)))
    evidence_ids = {row.id for row in evidence_rows}
    events = list(db.scalars(
        select(Event).where(Event.investigation_id == inv_id).order_by(Event.id)
    ))
    entities = list(db.scalars(select(Entity).where(Entity.investigation_id == inv_id)))
    entity_map = {(row.entity_type.value, row.normalized_value): row for row in entities}

    occurrences: list[dict[str, Any]] = []
    entities_created = 0
    for event in events:
        if event.evidence_id not in evidence_ids or not isinstance(event.raw_record, (dict, list)):
            continue
        for value in extract_structured_entities(event.raw_record):
            key = (value.entity_type, value.normalized_value)
            entity = entity_map.get(key)
            if entity is None:
                entity = Entity(
                    investigation_id=inv_id, entity_type=GraphEntityType(value.entity_type),
                    label=value.label, normalized_value=value.normalized_value,
                    attributes={"structured_fields": [value.field]}, origin=EventOrigin.extracted,
                    source_evidence_id=event.evidence_id, is_fictional=bool(inv.is_synthetic),
                )
                db.add(entity)
                db.flush()
                entity_map[key] = entity
                entities_created += 1
            else:
                attrs = dict(entity.attributes or {})
                fields = sorted(set(attrs.get("structured_fields", [])) | {value.field})
                if fields != attrs.get("structured_fields", []):
                    attrs["structured_fields"] = fields
                    entity.attributes = attrs
            occurrences.append({
                "entity_id": str(entity.id), "entity_type": value.entity_type,
                "evidence_id": str(event.evidence_id), "event_id": str(event.id),
            })

    proposals = shared_entity_proposals(occurrences, limit=_MAX_CORRELATION_PROPOSALS)
    time_records = [
        TimeRecord(str(event.id), str(event.evidence_id), event.occurred_at_utc)
        for event in events if event.evidence_id is not None and event.occurred_at_utc is not None
    ]
    proposals.extend(time_proximity_proposals(
        time_records, window_seconds=window_seconds, limit=_MAX_CORRELATION_PROPOSALS
    ))
    metadata_rows = _latest_metadata(db, inv_id)
    proposals.extend(shared_metadata_proposals(metadata_rows, limit=_MAX_CORRELATION_PROPOSALS))

    existing = set(db.execute(select(
        EvidenceRelationship.src_type, EvidenceRelationship.src_id,
        EvidenceRelationship.dst_type, EvidenceRelationship.dst_id,
        EvidenceRelationship.relation_type,
    ).where(EvidenceRelationship.investigation_id == inv_id,
            EvidenceRelationship.basis == RelationBasis.inferred)).all())
    by_rule: Counter[str] = Counter()
    relationship_count = 0
    for proposal in proposals:
        endpoint_key = (
            NodeType(proposal.src_type), uuid.UUID(proposal.src_id),
            NodeType(proposal.dst_type), uuid.UUID(proposal.dst_id),
            RelationType(proposal.relation_type),
        )
        if endpoint_key in existing:
            continue
        if endpoint_key[1] == endpoint_key[3] and endpoint_key[0] == endpoint_key[2]:
            continue
        row = EvidenceRelationship(
            investigation_id=inv_id, src_type=endpoint_key[0], src_id=endpoint_key[1],
            dst_type=endpoint_key[2], dst_id=endpoint_key[3], relation_type=endpoint_key[4],
            basis=RelationBasis.inferred, status=RelationStatus.proposed,
            rule_id=proposal.rule_id, rationale=proposal.rationale,
            confidence=proposal.confidence, supporting=proposal.supporting,
        )
        db.add(row)
        existing.add(endpoint_key)
        by_rule[proposal.rule_id] += 1
        relationship_count += 1
    _audit(db, inv_id, access.user.id, ctx, "GRAPH_CORRELATION_RUN", "investigation", inv_id,
           {"entities_created": entities_created, "relationships_created": relationship_count,
            "by_rule": dict(by_rule), "window_seconds": window_seconds})
    db.commit()
    return {
        "entities_created": entities_created, "relationships_created": relationship_count,
        "by_rule": dict(sorted(by_rule.items())), "truncated": False,
        "parameters": {"window_seconds": window_seconds, "proposal_limit_per_rule": _MAX_CORRELATION_PROPOSALS},
    }


def export_graph(db: Session, access, format: str, ctx: RequestContext) -> tuple[bytes, str, str]:
    graph = _load_graph(db, access.investigation.id)
    if format == "json":
        content, media_type, extension = graph_json(graph), "application/json", "json"
    elif format == "graphml":
        content, media_type, extension = graph_graphml(graph), "application/graphml+xml", "graphml"
    else:
        raise AppError("VALIDATION_ERROR", "format must be json or graphml", 422)
    _audit(db, access.investigation.id, access.user.id, ctx, "GRAPH_EXPORTED", "investigation",
           access.investigation.id, {"format": format, "node_count": graph.number_of_nodes(),
                                     "edge_count": graph.number_of_edges()})
    db.commit()
    filename = f"tracepoint-{access.investigation.case_number}-graph.{extension}"
    return content, media_type, filename
