from tests.evidence_helpers import API, make_case, process_all, upload_one
from tests.helpers import PASSWORD


CSV = (
    "timestamp,actor,action,remote_ip\n"
    "2026-01-02T03:04:05Z,analyst-a,login,203.0.113.18\n"
    "2026-01-02T03:05:10Z,analyst-b,file_read,203.0.113.18\n"
    "2026-01-02T03:06:20Z,analyst-a,logout,203.0.113.18\n"
).encode()


def test_acceptance_workflows_a_through_h_in_one_investigation(new_user, db_session):
    """Integrated A-H journey; uses only the test DB and generated synthetic records."""
    lead = new_user("acceptance-lead@example.com", "Acceptance Lead")
    member = new_user("acceptance-member@example.com", "Acceptance Member")
    outsider = new_user("acceptance-outsider@example.com", "Acceptance Outsider")

    # A — register/login via fixture, then create and open a real case.
    created = lead.post(f"{API}/investigations", json={
        "title": "Integrated acceptance case", "description": "Synthetic A-H workflow",
        "tags": ["acceptance", "synthetic"],
    })
    assert created.status_code == 201, created.text
    investigation_id = created.json()["id"]
    base = f"{API}/investigations/{investigation_id}"
    assert lead.get(base).status_code == 200

    # B — validate/store the original, calculate SHA-256, process, and verify it.
    evidence = upload_one(lead, investigation_id, "access-log.csv", CSV, "text/csv")
    assert evidence["sha256"] and evidence["size_bytes"] == len(CSV)
    assert process_all(db_session) >= 1
    verified = lead.post(f"{base}/evidence/{evidence['id']}/verify")
    assert verified.status_code == 200 and verified.json()["result"] == "verified"

    # C — map/extract events, then follow an event back to its evidence locator.
    mapping = lead.put(f"{base}/evidence/{evidence['id']}/mapping", json={
        "timestamp_field": "timestamp", "timezone": "UTC", "title_field": "actor",
        "description_fields": ["action"],
    })
    assert mapping.status_code == 200, mapping.text
    extracted = lead.post(f"{base}/evidence/{evidence['id']}/events/extract")
    assert extracted.status_code == 200, extracted.text
    events = lead.get(f"{base}/events")
    assert events.status_code == 200 and events.json()["total"] == 3
    event = events.json()["items"][0]
    detail = lead.get(f"{base}/events/{event['id']}")
    assert detail.status_code == 200 and detail.json()["evidence_display_id"] == "EV-0001"

    # D — construct and inspect a graph with an explicitly reasoned manual relation.
    first = lead.post(f"{base}/entities", json={"entity_type": "account", "label": "analyst-a"})
    second = lead.post(f"{base}/entities", json={"entity_type": "ip_address", "label": "203.0.113.18"})
    assert first.status_code == second.status_code == 201
    relation = lead.post(f"{base}/relationships", json={
        "src_type": "entity", "src_id": first.json()["id"],
        "dst_type": "entity", "dst_id": second.json()["id"],
        "relation_type": "associated_with", "rationale": "Both values occur in the synthetic access log.",
    })
    assert relation.status_code == 201, relation.text
    graph = lead.get(f"{base}/graph")
    assert graph.status_code == 200 and graph.json()["edges"]

    # E — grounded assistant search and deterministic case-count answer.
    conversation = lead.post(f"{base}/assistant/conversations", json={"title": "Acceptance review"})
    assert conversation.status_code == 201, conversation.text
    answer = lead.post(
        f"{base}/assistant/conversations/{conversation.json()['id']}/messages",
        json={"content": "How many evidence files are in this investigation?"},
    )
    assert answer.status_code == 200 and answer.json()["mode"] == "deterministic"
    search = lead.post(f"{base}/assistant/search", json={"query": "analyst-a file_read"})
    assert search.status_code == 200 and search.json()["items"]

    # F — verify append-only custody and audit chains after the workflow activity.
    custody = lead.post(f"{base}/custody/verify")
    audit = lead.post(f"{base}/audit/verify")
    assert custody.status_code == audit.status_code == 200
    assert custody.json()["valid"] is True and audit.json()["valid"] is True

    # G — create a finding with provenance, generate the real PDF, then download it.
    finding = lead.post(f"{base}/findings", json={
        "title": "Synthetic repeated source address", "category": "access",
        "summary": "The same test-net source address appears in three events.",
        "confidence": "medium", "limitations": "All records in this acceptance workflow are synthetic.",
    })
    assert finding.status_code == 201, finding.text
    links = lead.put(f"{base}/findings/{finding.json()['id']}/links", json={"links": [
        {"link_type": "evidence", "target_id": evidence["id"], "observation": "Source CSV contains the values."},
        {"link_type": "event", "target_id": event["id"], "observation": "First parsed event provides a locator."},
    ]})
    assert links.status_code == 200, links.text
    report = lead.post(f"{base}/reports", json={"title": "A-H acceptance report"})
    assert report.status_code == 201, report.text
    download = lead.get(f"{base}/reports/{report.json()['id']}/download")
    assert download.status_code == 200 and download.content.startswith(b"%PDF")

    # H — membership permits access, but a non-member gets an existence-hiding 404.
    added = lead.post(f"{base}/members", json={"user_id": member.id, "member_role": "member"})
    assert added.status_code == 201, added.text
    assert member.get(f"{base}/evidence").status_code == 200
    assert member.get(f"{base}/reports").status_code == 200
    assert outsider.get(base).status_code == 404
    assert outsider.get(f"{base}/evidence").status_code == 404

    assert lead.post(f"{API}/auth/login", json={
        "email": lead.email, "password": PASSWORD,
    }).status_code == 200
