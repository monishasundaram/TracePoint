import json
import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from types import SimpleNamespace as NS

import networkx as nx

from app.graph_engine.analysis import analyze_graph
from app.graph_engine.builder import build_graph, filter_graph
from app.graph_engine.export import graph_graphml, graph_json
from app.graph_engine.rules import TimeRecord, close_event_pairs, extract_structured_entities
from app.intelligence.correlation import (
    shared_entity_proposals, shared_metadata_proposals, time_proximity_proposals,
)


class V(str, Enum):
    csv = "csv"
    person = "person"
    processed = "processed"
    verified = "verified"
    extracted = "extracted"
    parsed = "parsed"
    entity = "entity"
    evidence = "evidence"
    associated_with = "associated_with"
    inferred = "inferred"
    proposed = "proposed"


def _graph_fixture():
    inv = uuid.uuid4()
    e1, e2 = uuid.uuid4(), uuid.uuid4()
    event_id, entity_id = uuid.uuid4(), uuid.uuid4()
    evidences = [
        NS(id=e1, display_id="EV-0001", original_filename="a.csv", detected_type=V.csv,
           status=V.processed, integrity_status=V.verified, sha256="a" * 64, duplicate_of_id=None),
        NS(id=e2, display_id="EV-0002", original_filename="b.csv", detected_type=V.csv,
           status=V.processed, integrity_status=V.verified, sha256="b" * 64, duplicate_of_id=e1),
    ]
    event = NS(id=event_id, display_id="EVT-0001", title="Login", origin=V.extracted,
               timestamp_status=V.parsed, occurred_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
               evidence_id=e1, source_locator={"row": 1}, raw_record={"user": "Alice"})
    entity = NS(id=entity_id, display_id="ENT-0001", label="Alice", entity_type=V.person,
                normalized_value="alice", origin=V.extracted, source_evidence_id=e1,
                attributes={"structured_fields": ["user"]}, is_fictional=False)
    inferred = NS(id=uuid.uuid4(), status=V.proposed, src_type=V.evidence, src_id=e1,
                  dst_type=V.evidence, dst_id=e2, relation_type=V.associated_with,
                  basis=V.inferred, confidence=0.75, rule_id="R-ENTITY-MENTION@1",
                  rationale="Shared structured entity is a heuristic.", supporting={"entities": []},
                  created_by=None, reviewed_by=None)
    return inv, evidences, [event], [entity], [inferred]


def test_structured_entity_extraction_uses_only_recognized_fields():
    values = extract_structured_entities({
        "user": " Alice ", "remote_ip": "2001:0db8::1", "message": "user=bob ip=192.0.2.1",
        "nested": {"hostname": "workstation-7"}, "ignored": {"unrecognized": "not an entity"},
        "account_id": "unknown", "src_ip": "not an IP",
    })
    assert {(item.entity_type, item.normalized_value) for item in values} == {
        ("person", "alice"), ("ip_address", "2001:db8::1"), ("device", "workstation-7"),
    }
    assert next(item for item in values if item.entity_type == "person").field == "user"


def test_close_event_pairs_are_cross_evidence_bounded_and_deterministic():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        TimeRecord("e1", "src1", start),
        TimeRecord("e2", "src1", start + timedelta(seconds=15)),
        TimeRecord("e3", "src2", start + timedelta(seconds=30)),
        TimeRecord("e4", "src3", start + timedelta(seconds=200)),
    ]
    pairs = close_event_pairs(rows, window_seconds=60)
    assert [(p.earlier_event_id, p.later_event_id) for p in pairs] == [("e1", "e3"), ("e2", "e3")]
    assert time_proximity_proposals(rows, window_seconds=60)[0].rule_id == "R-TIME-PROX@1"


def test_metadata_proposals_hash_values_and_are_bounded():
    rows = [
        (NS(id="m1", evidence_id="ev1", namespace="exif", key="Make", value="ExampleCam"), "job1"),
        (NS(id="m2", evidence_id="ev2", namespace="exif", key="Make", value=" examplecam "), "job2"),
        (NS(id="m3", evidence_id="ev3", namespace="exif", key="Comment", value="ExampleCam"), "job3"),
    ]
    proposals = shared_metadata_proposals(rows, limit=1)
    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal.rule_id == "R-META-SHARED@1" and proposal.confidence == 0.6
    assert "examplecam" not in json.dumps(proposal.supporting)
    assert proposal.relation_type == "shares_metadata_with"


def test_graph_builder_records_sources_entities_duplicates_and_inferred_status():
    _, evidences, events, entities, relationships = _graph_fixture()
    graph = build_graph(evidences, events, entities, relationships)
    assert isinstance(graph, nx.MultiDiGraph)
    assert graph.number_of_nodes() == 4
    assert graph.has_edge(f"event:{events[0].id}", f"evidence:{evidences[0].id}")
    assert graph.has_edge(f"event:{events[0].id}", f"entity:{entities[0].id}")
    inferred_edges = [attrs for _, _, attrs in graph.edges(data=True) if attrs["basis"] == "inferred"]
    assert len(inferred_edges) == 1
    assert inferred_edges[0]["basis"] == "inferred" and inferred_edges[0]["status"] == "proposed"
    assert any(attrs["relation_type"] == "duplicate_of" for _, _, attrs in graph.edges(data=True))


def test_graph_filter_analysis_and_exports_are_stable():
    _, evidences, events, entities, relationships = _graph_fixture()
    graph = build_graph(evidences, events, entities, relationships)
    selected = filter_graph(graph, node_types=["entity", "evidence"], bases=["inferred"])
    assert all(attrs["node_type"] in {"entity", "evidence"} for _, attrs in selected.nodes(data=True))
    assert all(attrs["basis"] == "inferred" for _, _, attrs in selected.edges(data=True))
    metrics = analyze_graph(graph)
    assert metrics["node_count"] == 4 and metrics["edge_count"] >= 3
    assert metrics["component_count"] == 1
    data = json.loads(graph_json(graph))
    assert data["directed"] and data["multigraph"] and len(data["nodes"]) == 4
    xml = graph_graphml(graph)
    assert xml.startswith(b"<?xml") and b"graphml" in xml.lower()
