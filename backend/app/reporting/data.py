from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    AuditLog, ChainOfCustody, Entity, Evidence, EvidenceProcessingJob, EvidenceRelationship,
    Event, Finding, FindingLink, Investigation, InvestigationNote, IntegrityStatus,
    TimestampStatus, User,
)
from app.reporting.sections import REPORT_SECTION_BY_ID, REPORT_SECTIONS
from app.services.audit_service import investigation_scope, verify_scope
from app.services.custody_service import verify_custody_chain
from app.services.finding_service import _target_label
from app.utils.time import utcnow


def _value(value: Any) -> str:
    if value is None:
        return "—"
    if hasattr(value, "value"):
        return str(value.value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (dict, list, tuple)):
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    else:
        text = str(value)
    return text if len(text) <= 1800 else text[:1799] + "…"


def _section(section_id: str, rows: list[list[Any]], columns: list[str], body: list[str] | None = None):
    spec = REPORT_SECTION_BY_ID[section_id]
    return {
        "id": section_id,
        "title": spec["title"],
        "description": spec["description"],
        "columns": columns,
        "rows": [[_value(value) for value in row] for row in rows],
        "body": body or [],
    }


def assemble_report(
    db: Session,
    investigation_id: uuid.UUID,
    *,
    report_id: uuid.UUID,
    title: str,
    selected_sections: tuple[str, ...],
    date_from: datetime | None,
    date_to: datetime | None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Return (case metadata, selected section data, immutable source snapshot)."""
    investigation = db.get(Investigation, investigation_id)
    if investigation is None or investigation.deleted_at is not None:
        raise ValueError("Investigation not found")

    evidence = list(db.scalars(
        select(Evidence).where(Evidence.investigation_id == investigation_id)
        .order_by(Evidence.evidence_no)
    ))
    evidence_by_id = {item.id: item for item in evidence}
    evidence_no_by_id = {item.id: item.display_id for item in evidence}
    jobs = list(db.execute(
        select(EvidenceProcessingJob, Evidence.evidence_no)
        .join(Evidence, Evidence.id == EvidenceProcessingJob.evidence_id)
        .where(Evidence.investigation_id == investigation_id)
        .order_by(EvidenceProcessingJob.queued_at, EvidenceProcessingJob.id)
    ))

    event_stmt = select(Event).where(Event.investigation_id == investigation_id)
    if date_from is not None:
        event_stmt = event_stmt.where(or_(Event.occurred_at_utc.is_(None), Event.occurred_at_utc >= date_from))
    if date_to is not None:
        event_stmt = event_stmt.where(or_(Event.occurred_at_utc.is_(None), Event.occurred_at_utc <= date_to))
    events = list(db.scalars(event_stmt.order_by(Event.occurred_at_utc.nulls_last(), Event.event_no)))
    entities = list(db.scalars(
        select(Entity).where(Entity.investigation_id == investigation_id)
        .order_by(Entity.entity_type, Entity.label, Entity.id)
    ))
    relationships = list(db.scalars(
        select(EvidenceRelationship).where(EvidenceRelationship.investigation_id == investigation_id)
        .order_by(EvidenceRelationship.created_at, EvidenceRelationship.id)
    ))
    findings = list(db.execute(
        select(Finding, User.display_name)
        .join(User, User.id == Finding.author_id)
        .where(Finding.investigation_id == investigation_id)
        .order_by(Finding.finding_no)
    ))
    notes = list(db.execute(
        select(InvestigationNote, User.display_name)
        .join(User, User.id == InvestigationNote.author_id)
        .where(InvestigationNote.investigation_id == investigation_id)
        .order_by(InvestigationNote.pinned.desc(), InvestigationNote.created_at, InvestigationNote.id)
    ))
    custody = list(db.execute(
        select(ChainOfCustody, User.display_name)
        .join(User, User.id == ChainOfCustody.actor_id)
        .where(ChainOfCustody.investigation_id == investigation_id)
        .order_by(ChainOfCustody.seq)
    ))
    audit_scope = investigation_scope(investigation_id)
    audit = list(db.execute(
        select(AuditLog, User.display_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.scope == audit_scope)
        .order_by(AuditLog.seq)
    ))

    custody_verification = verify_custody_chain(db, investigation_id)
    audit_verification = verify_scope(db, audit_scope)
    integrity_counts = {status.value: 0 for status in IntegrityStatus}
    for item in evidence:
        integrity_counts[item.integrity_status.value] += 1
    last_verified = db.scalar(select(func.max(Evidence.last_verified_at)).where(Evidence.investigation_id == investigation_id))
    integrity_summary = {
        "total": len(evidence), **integrity_counts,
        "last_verified_at": last_verified.isoformat() if last_verified else None,
    }
    timestamp_counts = {status.value: 0 for status in TimestampStatus}
    timezone_counts: dict[str, int] = {}
    for event in events:
        timestamp_counts[event.timestamp_status.value] += 1
        timezone_counts[event.tz_basis.value] = timezone_counts.get(event.tz_basis.value, 0) + 1

    row_counts = {
        "evidence": len(evidence), "processing_jobs": len(jobs), "events_in_scope": len(events),
        "entities": len(entities), "relationships": len(relationships), "findings": len(findings),
        "finding_links": db.scalar(select(func.count()).select_from(FindingLink).join(
            Finding, Finding.id == FindingLink.finding_id
        ).where(Finding.investigation_id == investigation_id)) or 0,
        "notes": len(notes), "custody_entries": len(custody), "audit_entries": len(audit),
    }
    case = {
        "case_number": investigation.case_number,
        "title": investigation.title,
        "description": investigation.description,
        "status": investigation.status.value,
        "tags": list(investigation.tags),
        "created_at": investigation.created_at.isoformat(),
        "report_id": str(report_id),
        "report_title": title,
    }

    all_sections: dict[str, dict[str, Any]] = {
        "case_overview": _section("case_overview", [
            ["Case number", case["case_number"]], ["Title", case["title"]],
            ["Status", case["status"]], ["Description", case["description"] or "—"],
            ["Tags", ", ".join(case["tags"]) or "—"], ["Created", case["created_at"]],
            ["Report ID", case["report_id"]], ["Generated", utcnow().isoformat()],
        ], ["Field", "Value"]),
        "executive_summary": _section("executive_summary", [
            ["Evidence items", len(evidence)], ["Events in selected range", len(events)],
            ["Findings", len(findings)], ["Entities", len(entities)],
            ["Relationships", len(relationships)], ["Integrity mismatches", integrity_counts["mismatch"]],
            ["Missing originals", integrity_counts["missing"]],
        ], ["Measure", "Count"], [
            "This summary is computed from stored investigation records. It does not make a finding about cause, intent, or culpability."
        ]),
        "scope_methodology": _section("scope_methodology", [
            ["Selected sections", ", ".join(selected_sections)],
            ["Event time from", date_from.isoformat() if date_from else "No lower bound"],
            ["Event time to", date_to.isoformat() if date_to else "No upper bound"],
            ["Event date rule", "Parsed events are filtered by UTC time; events without parsed times remain visible."],
            ["Other records", "Evidence, processing, entities, relationships, findings, notes, and full chain history are investigation-wide."],
            ["Analysis method", "Report tables are generated from database records; no model-generated conclusions are inserted."],
        ], ["Scope item", "Value"]),
        "evidence_inventory": _section("evidence_inventory", [[
            item.display_id, item.original_filename, item.detected_type.value, item.size_bytes,
            item.sha256, item.created_at, item.integrity_status.value, item.status.value,
        ] for item in evidence], ["Evidence", "Filename", "Type", "Bytes", "Recorded SHA-256", "Uploaded", "Integrity", "Processing"]),
        "integrity_status": _section("integrity_status", [
            ["Evidence total", integrity_summary["total"]],
            ["Verified", integrity_counts["verified"]],
            ["Unverified", integrity_counts["unverified"]],
            ["Mismatch", integrity_counts["mismatch"]],
            ["Missing", integrity_counts["missing"]],
            ["Last file verification", integrity_summary["last_verified_at"] or "Never"],
        ], ["Status", "Count / time"], [
            "A mismatch means current content differs from the hash recorded at upload. It does not establish cause, intent, or malicious modification."
        ]),
        "processing_history": _section("processing_history", [[
            f"EV-{evidence_no:04d}", job.kind.value, job.status.value,
            job.processor_name or "—", job.processor_version or "—", job.queued_at,
            job.finished_at or "—", job.error_code or "—", job.error_message or "—",
        ] for job, evidence_no in jobs], ["Evidence", "Job", "Status", "Processor", "Version", "Queued", "Finished", "Error code", "Error message"]),
        "timeline": _section("timeline", [[
            event.display_id, event.occurred_at_utc or "Undated", event.timestamp_status.value,
            event.title, event.evidence_id and evidence_by_id[event.evidence_id].display_id or "—",
            event.source_locator, event.origin.value,
        ] for event in events], ["Event", "UTC time", "Timestamp status", "Title", "Source", "Locator", "Origin"]),
        "timeline_quality": _section("timeline_quality", [
            ["Timestamp status", status, count] for status, count in sorted(timestamp_counts.items())
        ] + [["Time-zone basis", basis, count] for basis, count in sorted(timezone_counts.items())],
            ["Measure", "Value", "Count"], [
                "Naive or ambiguous source timestamps are not silently resolved; inspect the timeline and source mapping for the recorded basis."
            ]),
        "entity_index": _section("entity_index", [[
            entity.display_id, entity.entity_type.value, entity.label, entity.origin.value,
            evidence_no_by_id.get(entity.source_evidence_id, "—"), entity.attributes,
        ] for entity in entities], ["Entity", "Type", "Label", "Origin", "Source evidence", "Attributes"]),
        "relationship_analysis": _section("relationship_analysis", [[
            relation.src_type.value, str(relation.src_id), relation.relation_type.value,
            relation.dst_type.value, str(relation.dst_id), relation.basis.value,
            relation.status.value, relation.rule_id or "—", relation.confidence,
            relation.rationale, relation.reviewed_at or "—",
        ] for relation in relationships], ["Source type", "Source ID", "Relation", "Target type", "Target ID", "Basis", "Review state", "Rule", "Confidence", "Rationale", "Reviewed"]),
        "findings_register": _section("findings_register", [[
            finding.display_id, finding.title, finding.category or "—", finding.status.value,
            finding.confidence.value, finding.summary, finding.limitations or "—", author,
        ] for finding, author in findings], ["Finding", "Title", "Category", "Status", "Confidence", "Summary", "Limitations", "Author"]),
        "investigator_notes": _section("investigator_notes", [[
            note.created_at, author, "Yes" if note.pinned else "No", note.body,
        ] for note, author in notes], ["Created", "Author", "Pinned", "Note"]),
        "custody_history": _section("custody_history", [[
            row.seq, row.occurred_at, row.action,
            evidence_no_by_id.get(row.evidence_id, "Case-level"), actor,
            row.entry_hash, row.details,
        ] for row, actor in custody], ["Seq", "Time", "Action", "Evidence", "Actor", "Entry hash", "Details"], [
            f"Chain verifier: {'valid' if custody_verification.valid else 'invalid'}; entries checked: {custody_verification.entries_checked}; head: {custody_verification.head_hash or 'No entries'}."
        ]),
        "audit_and_limitations": _section("audit_and_limitations", [[
            row.seq, row.occurred_at, row.action, row.target_type or "—",
            str(row.target_id) if row.target_id else "—", actor, row.details,
        ] for row, actor in audit], ["Seq", "Time", "Action", "Target type", "Target ID", "Actor", "Details"], [
            f"Audit verifier: {'valid' if audit_verification.valid else 'invalid'}; entries checked: {audit_verification.entries_checked}; head: {audit_verification.head_hash or 'No entries'}.",
            "Hash chaining detects partial edits, reordering, and gaps; a privileged database owner may rewrite entries and recompute the chain.",
            "The chain head is not externally timestamped by this application. Preserve this report independently if it is used as an anchor.",
        ]),
    }

    link_rows: list[list[Any]] = []
    for finding, _author in findings:
        links = list(db.scalars(
            select(FindingLink).where(FindingLink.finding_id == finding.id)
            .order_by(FindingLink.link_type, FindingLink.target_id)
        ))
        for link in links:
            link_rows.append([
                finding.display_id, link.link_type.value, _target_label(db, investigation_id, link),
                link.target_id, link.observation or "—",
            ])
    all_sections["finding_provenance"] = _section(
        "finding_provenance", link_rows,
        ["Finding", "Source type", "Source", "Source record ID", "Investigator observation"],
    )

    selected = set(selected_sections)
    section_data = [all_sections[spec["id"]] for spec in REPORT_SECTIONS if spec["id"] in selected]
    chain_snapshot = {
        "custody": {
            "valid": custody_verification.valid,
            "entries_checked": custody_verification.entries_checked,
            "first_invalid_seq": custody_verification.first_invalid_seq,
            "reason": custody_verification.reason,
            "head_seq": custody_verification.entries_checked,
            "head_hash": custody_verification.head_hash,
        },
        "audit": {
            "valid": audit_verification.valid,
            "entries_checked": audit_verification.entries_checked,
            "first_invalid_seq": audit_verification.first_invalid_seq,
            "reason": audit_verification.reason,
            "head_seq": audit_verification.entries_checked,
            "head_hash": audit_verification.head_hash,
        },
    }
    snapshot = {
        "report_id": str(report_id),
        "generated_at": utcnow().isoformat(),
        "row_counts": row_counts,
        "integrity": integrity_summary,
        "chains": chain_snapshot,
        "sections": [section["id"] for section in section_data],
        "date_range": {
            "from": date_from.isoformat() if date_from else None,
            "to": date_to.isoformat() if date_to else None,
        },
    }
    graph_nodes: dict[str, dict[str, str]] = {}
    graph_edges: list[dict[str, str]] = []
    for rel in relationships:
        src = f"{rel.src_type.value}:{rel.src_id}"
        dst = f"{rel.dst_type.value}:{rel.dst_id}"
        graph_nodes.setdefault(src, {"id": src, "label": f"{rel.src_type.value} {str(rel.src_id)[:8]}"})
        graph_nodes.setdefault(dst, {"id": dst, "label": f"{rel.dst_type.value} {str(rel.dst_id)[:8]}"})
        graph_edges.append({
            "src": src, "dst": dst, "basis": rel.basis.value,
            "status": rel.status.value, "label": rel.relation_type.value,
        })
    return case, {"sections": section_data, "graph": {"nodes": list(graph_nodes.values()), "edges": graph_edges}}, snapshot
