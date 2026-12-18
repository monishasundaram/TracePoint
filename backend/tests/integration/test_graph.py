import json
import uuid

from tests.evidence_helpers import API, make_case, process_all, upload_one


def _extract_csv(actor, inv, db_session, filename, username, timestamp):
    content = f"ts,user,remote_ip\n{timestamp},{username},203.0.113.8\n".encode()
    evidence = upload_one(actor, inv, filename, content, "text/csv")
    process_all(db_session)
    mapping = {"timestamp_field": "ts", "timezone": "UTC", "title_field": "user"}
    saved = actor.put(
        f"{API}/investigations/{inv}/evidence/{evidence['id']}/mapping", json=mapping
    )
    assert saved.status_code == 200, saved.text
    extracted = actor.post(f"{API}/investigations/{inv}/evidence/{evidence['id']}/events/extract")
    assert extracted.status_code == 200, extracted.text
    return evidence


def test_manual_entities_relationship_validation_graph_analysis_and_export(new_user):
    actor = new_user("graph-manual@example.com")
    inv = make_case(actor)
    base = f"{API}/investigations/{inv}"
    first = actor.post(f"{base}/entities", json={"entity_type": "person", "label": " Alice  Example "})
    second = actor.post(f"{base}/entities", json={"entity_type": "device", "label": "Workstation-7"})
    assert first.status_code == second.status_code == 201, (first.text, second.text)
    assert first.json()["label"] == "Alice Example" and first.json()["origin"] == "manual"
    assert actor.post(f"{base}/entities", json={"entity_type": "person", "label": "alice example"}).status_code == 409

    body = {
        "src_type": "entity", "src_id": first.json()["id"],
        "dst_type": "entity", "dst_id": second.json()["id"],
        "relation_type": "associated_with", "rationale": "Analyst observed a shared device record.",
    }
    relation = actor.post(f"{base}/relationships", json=body)
    assert relation.status_code == 201, relation.text
    assert relation.json()["basis"] == "manual" and relation.json()["status"] == "accepted"

    graph = actor.get(f"{base}/graph")
    assert graph.status_code == 200, graph.text
    assert len(graph.json()["nodes"]) == 2 and len(graph.json()["edges"]) == 1
    assert actor.get(f"{base}/graph/nodes/entity/{first.json()['id']}").status_code == 200
    expanded = actor.get(f"{base}/graph/expand", params={"node": f"entity:{first.json()['id']}", "hops": 1})
    assert expanded.status_code == 200 and len(expanded.json()["nodes"]) == 2
    analysis = actor.get(f"{base}/graph/analysis")
    assert analysis.status_code == 200 and analysis.json()["component_count"] == 1
    listing = actor.get(f"{base}/entities", params={"entity_type": "person", "q": "alice"})
    assert listing.status_code == 200 and listing.json()["total"] == 1
    exported = actor.get(f"{base}/graph/export", params={"format": "json"})
    assert exported.status_code == 200 and json.loads(exported.content)["nodes"]
    graphml = actor.get(f"{base}/graph/export", params={"format": "graphml"})
    assert graphml.status_code == 200 and b"graphml" in graphml.content.lower()


def test_correlation_is_idempotent_and_inferred_edges_never_become_verified(new_user, db_session):
    actor = new_user("graph-correlate@example.com")
    inv = make_case(actor)
    _extract_csv(actor, inv, db_session, "one.csv", "alice", "2026-01-02T03:04:05Z")
    _extract_csv(actor, inv, db_session, "two.csv", "alice", "2026-01-02T03:04:35Z")
    base = f"{API}/investigations/{inv}"

    first = actor.post(f"{base}/graph/correlate")
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["entities_created"] >= 2
    assert result["relationships_created"] >= 1
    assert set(result["by_rule"]) & {"R-ENTITY-MENTION@1", "R-TIME-PROX@1"}
    second = actor.post(f"{base}/graph/correlate")
    assert second.status_code == 200 and second.json()["entities_created"] == 0
    assert second.json()["relationships_created"] == 0

    graph = actor.get(f"{base}/graph")
    inferred = [edge for edge in graph.json()["edges"] if edge["basis"] == "inferred"]
    assert inferred and all(edge["status"] == "proposed" for edge in inferred)
    event = actor.get(f"{base}/events").json()["items"][0]
    detail = actor.get(f"{base}/graph/nodes/event/{event['id']}")
    assert detail.status_code == 200 and any(
        source["node_type"] == "evidence" for source in detail.json()["source_records"]
    )
    relationship_id = inferred[0]["id"]
    impossible = actor.patch(f"{base}/relationships/{relationship_id}", json={"status": "verified"})
    assert impossible.status_code == 422
    reviewed = actor.patch(f"{base}/relationships/{relationship_id}", json={"status": "accepted"})
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["basis"] == "inferred" and reviewed.json()["status"] == "accepted"
    assert reviewed.json()["reviewed_by"] == actor.id
    again = actor.patch(f"{base}/relationships/{relationship_id}", json={"status": "rejected"})
    assert again.status_code == 409


def test_cross_investigation_relationship_endpoint_and_membership_are_hidden(new_user):
    actor = new_user("graph-scope-a@example.com")
    other = new_user("graph-scope-b@example.com")
    inv_a, inv_b = make_case(actor), make_case(other)
    base_a = f"{API}/investigations/{inv_a}"
    foreign = other.post(f"{API}/investigations/{inv_b}/entities", json={
        "entity_type": "account", "label": "foreign-account",
    })
    assert foreign.status_code == 201, foreign.text
    own = actor.post(f"{base_a}/entities", json={"entity_type": "account", "label": "local-account"})
    assert own.status_code == 201, own.text
    body = {
        "src_type": "entity", "src_id": own.json()["id"],
        "dst_type": "entity", "dst_id": foreign.json()["id"],
        "relation_type": "associated_with", "rationale": "This must not cross case boundaries.",
    }
    assert actor.post(f"{base_a}/relationships", json=body).status_code == 404
    assert other.get(f"{base_a}/graph").status_code == 404
    assert actor.get(f"{API}/investigations/{inv_b}/graph").status_code == 404


def test_invalid_ip_entity_and_unknown_expansion_are_rejected(new_user):
    actor = new_user("graph-validation@example.com")
    inv = make_case(actor)
    base = f"{API}/investigations/{inv}"
    bad_ip = actor.post(f"{base}/entities", json={"entity_type": "ip_address", "label": "not-an-ip"})
    assert bad_ip.status_code == 422
    missing = actor.get(f"{base}/graph/nodes/event/{uuid.uuid4()}")
    assert missing.status_code == 404
    malformed = actor.get(f"{base}/graph/expand", params={"node": "not-a-node", "hops": 1})
    assert malformed.status_code == 422
