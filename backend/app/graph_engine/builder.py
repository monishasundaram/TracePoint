from __future__ import annotations

from typing import Iterable

import networkx as nx

from app.graph_engine.rules import extract_structured_entities


def node_key(node_type: str, node_id: object) -> str:
    return f"{node_type}:{node_id}"


def build_graph(
    evidences: Iterable,
    events: Iterable,
    entities: Iterable,
    relationships: Iterable,
    *,
    include_rejected: bool = False,
) -> nx.MultiDiGraph:
    """Build an in-memory graph. Database rows are scoped by the caller to one investigation."""
    graph = nx.MultiDiGraph()
    evidence_rows = list(evidences)
    event_rows = list(events)
    entity_rows = list(entities)
    relationship_rows = list(relationships)
    evidence_by_id = {str(row.id): row for row in evidence_rows}
    entities_by_value = {(row.entity_type.value, row.normalized_value): row for row in entity_rows}

    for row in evidence_rows:
        key = node_key("evidence", row.id)
        graph.add_node(
            key, node_type="evidence", id=str(row.id), display_id=row.display_id,
            label=row.original_filename, evidence_type=row.detected_type.value,
            status=row.status.value, integrity_status=row.integrity_status.value,
            sha256=row.sha256, duplicate_of_id=str(row.duplicate_of_id) if row.duplicate_of_id else None,
        )
    for row in event_rows:
        key = node_key("event", row.id)
        graph.add_node(
            key, node_type="event", id=str(row.id), display_id=row.display_id, label=row.title,
            origin=row.origin.value, timestamp_status=row.timestamp_status.value,
            occurred_at_utc=row.occurred_at_utc.isoformat() if row.occurred_at_utc else None,
            evidence_id=str(row.evidence_id) if row.evidence_id else None,
            source_locator=row.source_locator,
        )
    for row in entity_rows:
        key = node_key("entity", row.id)
        graph.add_node(
            key, node_type="entity", id=str(row.id), display_id=row.display_id, label=row.label,
            entity_type=row.entity_type.value, origin=row.origin.value,
            source_evidence_id=str(row.source_evidence_id) if row.source_evidence_id else None,
            attributes=row.attributes or {}, is_fictional=bool(row.is_fictional),
        )

    # These edges are facts derived directly from the database's source relations.
    for event in event_rows:
        if event.evidence_id is None or str(event.evidence_id) not in evidence_by_id:
            continue
        source, target = node_key("event", event.id), node_key("evidence", event.evidence_id)
        graph.add_edge(
            source, target, key=f"source:{event.id}", id=f"source:{event.id}",
            relation_type="connected_through_event", basis="verified", status="accepted",
            rule_id="R-EVENT-SOURCE@1", rationale="This event was extracted from this evidence item.",
            confidence=1.0, supporting={"event_id": str(event.id), "evidence_id": str(event.evidence_id)},
        )
        # Structured-field mentions are deterministic; narrative text is not inspected.
        if isinstance(event.raw_record, (dict, list)):
            for value in extract_structured_entities(event.raw_record):
                entity = entities_by_value.get((value.entity_type, value.normalized_value))
                if entity is None:
                    continue
                graph.add_edge(
                    source, node_key("entity", entity.id), key=f"mention:{event.id}:{entity.id}",
                    id=f"mention:{event.id}:{entity.id}", relation_type="mentions", basis="verified",
                    status="accepted", rule_id="R-STRUCTURED-ENTITY@1",
                    rationale=f"Structured field '{value.field}' contains this entity value.",
                    confidence=1.0,
                    supporting={"event_id": str(event.id), "field": value.field,
                                "source_locator": event.source_locator},
                )

    for row in evidence_rows:
        duplicate_id = row.duplicate_of_id
        if duplicate_id is not None and str(duplicate_id) in evidence_by_id:
            source, target = node_key("evidence", row.id), node_key("evidence", duplicate_id)
            graph.add_edge(
                source, target, key=f"duplicate:{row.id}", id=f"duplicate:{row.id}",
                relation_type="duplicate_of", basis="verified", status="accepted",
                rule_id="R-HASH-DUP@1", rationale="The evidence records have identical SHA-256 hashes.",
                confidence=1.0, supporting={"sha256": row.sha256},
            )

    for row in relationship_rows:
        if row.status.value == "rejected" and not include_rejected:
            continue
        source = node_key(row.src_type.value, row.src_id)
        target = node_key(row.dst_type.value, row.dst_id)
        if source not in graph or target not in graph:
            continue
        confidence = float(row.confidence) if row.confidence is not None else None
        graph.add_edge(
            source, target, key=str(row.id), id=str(row.id),
            relation_type=row.relation_type.value, basis=row.basis.value, status=row.status.value,
            rule_id=row.rule_id, rationale=row.rationale, confidence=confidence,
            supporting=row.supporting or {}, created_by=str(row.created_by) if row.created_by else None,
            reviewed_by=str(row.reviewed_by) if row.reviewed_by else None,
        )
    graph.graph["directed"] = True
    graph.graph["multigraph"] = True
    return graph


def filter_graph(
    graph: nx.MultiDiGraph,
    *,
    node_types: list[str] | None = None,
    bases: list[str] | None = None,
    relation_types: list[str] | None = None,
    q: str | None = None,
    include_rejected: bool = False,
) -> nx.MultiDiGraph:
    keep_nodes = set(graph.nodes)
    if node_types:
        allowed = set(node_types)
        keep_nodes = {n for n in keep_nodes if graph.nodes[n].get("node_type") in allowed}
    if q and q.strip():
        term = q.casefold().strip()
        keep_nodes = {
            n for n in keep_nodes
            if term in " ".join(str(graph.nodes[n].get(k, "")) for k in ("label", "display_id", "id", "node_type")).casefold()
        }
    result = graph.subgraph(keep_nodes).copy()
    for src, dst, key, attrs in list(result.edges(keys=True, data=True)):
        if bases and attrs.get("basis") not in set(bases):
            result.remove_edge(src, dst, key)
            continue
        if relation_types and attrs.get("relation_type") not in set(relation_types):
            result.remove_edge(src, dst, key)
            continue
        if attrs.get("status") == "rejected" and not include_rejected:
            result.remove_edge(src, dst, key)
    return result
