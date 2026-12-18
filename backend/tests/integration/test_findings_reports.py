import uuid

import fitz
from sqlalchemy import desc, select

from app.models import AuditLog, ChainOfCustody, Report
from app.schemas.reports import ALL_REPORT_SECTIONS
from app.services.storage import get_storage
from tests.evidence_helpers import API, make_case


def _create_finding(actor, inv_id, *, title="Investigative finding", confidence="undetermined"):
    response = actor.post(f"{API}/investigations/{inv_id}/findings", json={
        "title": title, "category": "access", "summary": "Recorded observation from source material.",
        "confidence": confidence, "limitations": "Time range is incomplete.",
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_finding_crud_status_prerequisites_and_provenance(new_user):
    actor = new_user("phase9-finding@example.com")
    inv_id = make_case(actor)
    base = f"{API}/investigations/{inv_id}"
    finding = _create_finding(actor, inv_id)
    finding_id = finding["id"]
    assert finding["status"] == "draft" and finding["confidence"] == "undetermined"

    blocked = actor.post(f"{base}/findings/{finding_id}/status", json={"status": "under_review"})
    assert blocked.status_code == 409
    updated = actor.patch(f"{base}/findings/{finding_id}", json={"confidence": "high", "title": "Updated investigative finding"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["title"] == "Updated investigative finding"

    under_review = actor.post(f"{base}/findings/{finding_id}/status", json={"status": "under_review"})
    assert under_review.status_code == 200, under_review.text
    no_source = actor.post(f"{base}/findings/{finding_id}/status", json={"status": "confirmed"})
    assert no_source.status_code == 409

    entity = actor.post(f"{base}/entities", json={"entity_type": "account", "label": "source-account-9"})
    assert entity.status_code == 201, entity.text
    linked = actor.put(f"{base}/findings/{finding_id}/links", json={"links": [
        {"link_type": "entity", "target_id": entity.json()["id"], "observation": "Account is present in the reviewed record."}
    ]})
    assert linked.status_code == 200, linked.text
    assert linked.json()["link_count"] == 1
    confirmed = actor.post(f"{base}/findings/{finding_id}/status", json={"status": "confirmed"})
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "confirmed"
    cannot_remove_last_source = actor.put(f"{base}/findings/{finding_id}/links", json={"links": []})
    assert cannot_remove_last_source.status_code == 409

    detail = actor.get(f"{base}/findings/{finding_id}")
    assert detail.status_code == 200 and detail.json()["links"][0]["target_id"] == entity.json()["id"]
    listing = actor.get(f"{base}/findings", params={"status": "confirmed", "page": 1, "page_size": 25})
    assert listing.status_code == 200 and listing.json()["total"] == 1


def test_finding_links_reject_foreign_targets_and_investigations(new_user):
    actor = new_user("phase9-link-a@example.com")
    other = new_user("phase9-link-b@example.com")
    inv_a, inv_b = make_case(actor), make_case(other)
    finding = _create_finding(actor, inv_a)
    foreign_entity = other.post(f"{API}/investigations/{inv_b}/entities", json={
        "entity_type": "account", "label": "foreign-account-9",
    })
    assert foreign_entity.status_code == 201, foreign_entity.text
    base = f"{API}/investigations/{inv_a}"
    rejected = actor.put(f"{base}/findings/{finding['id']}/links", json={"links": [
        {"link_type": "entity", "target_id": foreign_entity.json()["id"], "observation": "Cross-case link must fail."}
    ]})
    assert rejected.status_code == 404
    assert other.get(f"{base}/findings").status_code == 404


def test_report_generates_all_required_sections_and_embeds_live_chain_heads(new_user, db_session):
    actor = new_user("phase9-report@example.com")
    inv_id = make_case(actor, title="Report source data case")
    base = f"{API}/investigations/{inv_id}"
    finding = _create_finding(actor, inv_id, title="DB-derived source finding", confidence="medium")
    entity = actor.post(f"{base}/entities", json={"entity_type": "account", "label": "report-account"})
    assert entity.status_code == 201
    linked = actor.put(f"{base}/findings/{finding['id']}/links", json={"links": [
        {"link_type": "entity", "target_id": entity.json()["id"], "observation": "Directly recorded source association."}
    ]})
    assert linked.status_code == 200

    response = actor.post(f"{base}/reports", json={})
    assert response.status_code == 201, response.text
    report_json = response.json()
    assert report_json["parameters"]["sections"] == list(ALL_REPORT_SECTIONS)
    assert report_json["source_snapshot"]["sections"] == list(ALL_REPORT_SECTIONS)
    assert report_json["source_snapshot"]["chains"]["custody"]["valid"] is True
    assert report_json["source_snapshot"]["chains"]["audit"]["valid"] is True

    report = db_session.get(Report, uuid.UUID(report_json["id"]))
    live_custody = db_session.scalar(select(ChainOfCustody).where(
        ChainOfCustody.investigation_id == uuid.UUID(inv_id)
    ).order_by(desc(ChainOfCustody.seq)).limit(1))
    live_audit = db_session.scalar(select(AuditLog).where(
        AuditLog.scope == f"inv:{inv_id}"
    ).order_by(desc(AuditLog.seq)).limit(1))
    assert report is not None and live_custody is not None and live_audit is not None
    assert report.source_snapshot["chains"]["custody"]["head_hash"] == live_custody.entry_hash
    assert report.source_snapshot["chains"]["audit"]["head_hash"] == live_audit.entry_hash

    listing = actor.get(f"{base}/reports", params={"page": 1, "page_size": 25})
    assert listing.status_code == 200 and listing.json()["total"] == 1
    downloaded = actor.get(f"{base}/reports/{report.id}/download")
    assert downloaded.status_code == 200 and downloaded.headers["content-type"] == "application/pdf"
    pdf = fitz.open(stream=downloaded.content, filetype="pdf")
    text = " ".join("\n".join(page.get_text() for page in pdf).split())
    required_titles = [
        "Case overview", "Executive summary", "Scope and methodology", "Evidence inventory",
        "Evidence integrity status", "Processing history", "Timeline of events",
        "Timeline quality and timestamp caveats", "Entity index", "Relationship analysis",
        "Findings register", "Finding provenance", "Investigator notes", "Chain of custody",
        "Audit history and limitations",
    ]
    for title in required_titles:
        assert title in text, f"Missing report section: {title}"
    assert "DB-derived source finding" in text


def test_report_download_detects_file_hash_mismatch_and_access_is_member_scoped(new_user, db_session):
    actor = new_user("phase9-report-hash@example.com")
    other = new_user("phase9-report-nonmember@example.com")
    inv_id = make_case(actor)
    response = actor.post(f"{API}/investigations/{inv_id}/reports", json={"sections": ["case_overview"]})
    assert response.status_code == 201, response.text
    report = response.json()
    assert other.get(f"{API}/investigations/{inv_id}/reports").status_code == 404

    row = actor.client.get(f"{API}/investigations/{inv_id}/reports?page=1&page_size=10", headers=actor.headers)
    assert row.status_code == 200
    stored = row.json()["items"][0]
    model_report = db_session.get(Report, uuid.UUID(report["id"]))
    assert model_report is not None
    report_path = get_storage().resolve(model_report.storage_key)
    report_path.write_bytes(b"tampered PDF bytes")
    mismatch = actor.get(f"{API}/investigations/{inv_id}/reports/{report['id']}/download")
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "REPORT_INTEGRITY_MISMATCH"
    assert stored["sha256"] == report["sha256"]
