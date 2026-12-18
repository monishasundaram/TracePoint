from __future__ import annotations

from typing import TypedDict


class ReportSection(TypedDict):
    id: str
    title: str
    description: str


REPORT_SECTIONS: tuple[ReportSection, ...] = (
    {"id": "case_overview", "title": "Case overview", "description": "Case identity and report metadata."},
    {"id": "executive_summary", "title": "Executive summary", "description": "A factual summary computed from investigation records."},
    {"id": "scope_methodology", "title": "Scope and methodology", "description": "Included sections, time range, and system methods."},
    {"id": "evidence_inventory", "title": "Evidence inventory", "description": "Evidence records and their recorded source hashes."},
    {"id": "integrity_status", "title": "Evidence integrity status", "description": "Stored-file hash checks and their limits."},
    {"id": "processing_history", "title": "Processing history", "description": "Evidence processing and verification jobs."},
    {"id": "timeline", "title": "Timeline of events", "description": "Events in the selected time range, with source locators."},
    {"id": "timeline_quality", "title": "Timeline quality and timestamp caveats", "description": "Parsed, missing, ambiguous, and invalid timestamps."},
    {"id": "entity_index", "title": "Entity index", "description": "Entities recorded for this investigation."},
    {"id": "relationship_analysis", "title": "Relationship analysis", "description": "Recorded relationships, basis, review state, and rationale."},
    {"id": "findings_register", "title": "Findings register", "description": "Investigator-authored findings and confidence/status."},
    {"id": "finding_provenance", "title": "Finding provenance", "description": "Evidence, event, entity, and relationship links for findings."},
    {"id": "investigator_notes", "title": "Investigator notes", "description": "Notes recorded by investigation members."},
    {"id": "custody_history", "title": "Chain of custody", "description": "Custody entries and the verified custody-chain head."},
    {"id": "audit_and_limitations", "title": "Audit history and limitations", "description": "Investigation audit entries, audit-chain head, and integrity limitations."},
)
REPORT_SECTION_IDS = tuple(section["id"] for section in REPORT_SECTIONS)
REPORT_SECTION_BY_ID = {section["id"]: section for section in REPORT_SECTIONS}
