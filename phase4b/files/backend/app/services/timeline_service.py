"""Timeline: event extraction, listing, manual events, annotations, comparison, anomalies, export.

Lock order across the codebase: investigation row -> (evidence row) -> custody advisory lock ->
audit advisory lock. Extraction runs inside the request (bounded at 50,000 events per evidence
item); its job record is created and finished in the same transaction.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, NoReturn

from sqlalchemy import bindparam, delete, func, insert, or_, select
from sqlalchemy.orm import Session, defer

from app.core.context import RequestContext
from app.core.errors import AppError, conflict, forbidden, not_found
from app.core.pagination import PageParams, paginate_rows
from app.models import (
    Evidence, EvidenceProcessingJob as Job, EvidenceType, IntegrityStatus, Investigation,
    InvestigationStatus, JobKind, JobStatus, MemberRole, User,
)
from app.models.event import Event, EventAnnotation, EventOrigin, TimestampStatus, TzBasis
from app.schemas.timeline import ManualEventIn, ManualEventUpdate
from app.security.permissions import InvestigationAccess
from app.services.analysis_service import _latest_analysis_job, _meta_map
from app.services.audit_service import append_audit, investigation_scope
from app.services.custody_service import append_custody
from app.services.processing_service import config_hash
from app.services.storage import get_storage
from app.timeline_engine.anomalies import (
    Anomaly, AnomalyParams, EventPoint, check_metadata_dates, detect_anomalies,
)
from app.timeline_engine.compare import compare_sources
from app.timeline_engine.extract import ExtractionError, extract_events
from app.timeline_engine.grouping import minute_group_key
from app.timeline_engine.timestamps import ParsedTimestamp, TimeConfig, parse_timestamp
from app.utils.hashing import sha256_hex
from app.utils.text import like_pattern
from app.utils.time import utcnow

BATCH = 1000
MAX_EXPORT_ROWS = 100_000
MAX_ANOMALY_POINTS = 300_000
UNDATED_PREVIEW = 100
EXPORT_COLUMNS = [
    "event_id", "origin", "occurred_at_utc", "timestamp_status", "original_timestamp", "original_timezone",
    "tz_basis", "precision", "timestamp_note", "title", "description", "category", "evidence_id",
    "source_locator", "group_key",
]
_HEAVY = (Event.raw_record, Event.source_locator, Event.inferred_from, Event.search_vector)
# Columns a re-extraction refreshes on an event that already exists (identity columns are untouched).
_UPDATE_FIELDS = (
    "occurred_at_utc", "timestamp_status", "original_timestamp_text", "original_tz", "tz_basis",
    "precision", "timestamp_note", "title", "description", "job_id", "source_locator", "raw_record",
    "group_key",
)


def _ensure_writable(inv: Investigation) -> None:
    if inv.status == InvestigationStatus.archived:
        raise conflict("Investigation is archived; unarchive it first")


def _chunks(items: list, size: int = BATCH):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt is not None else None


# ===================================================================== filters
@dataclass
class EventFilters:
    time_from: datetime | None = None
    time_to: datetime | None = None
    evidence_ids: list[uuid.UUID] = field(default_factory=list)
    origins: list[EventOrigin] = field(default_factory=list)
    statuses: list[TimestampStatus] = field(default_factory=list)
    category: str | None = None
    q: str | None = None
    group_key: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "from": _iso(self.time_from), "to": _iso(self.time_to),
            "evidence_id": [str(i) for i in self.evidence_ids], "origin": [o.value for o in self.origins],
            "timestamp_status": [s.value for s in self.statuses], "category": self.category,
            "q": self.q, "group_key": self.group_key,
        }


def _conditions(inv_id: uuid.UUID, f: EventFilters) -> list:
    conds = [Event.investigation_id == inv_id]
    if f.evidence_ids:
        conds.append(Event.evidence_id.in_(f.evidence_ids))
    if f.origins:
        conds.append(Event.origin.in_(f.origins))
    if f.category:
        conds.append(Event.category == f.category)
    if f.group_key:
        conds.append(Event.group_key == f.group_key)
    if f.q and f.q.strip():
        q = f.q.strip()
        conds.append(or_(
            Event.search_vector.op("@@", is_comparison=True)(func.plainto_tsquery("simple", q)),
            Event.title.ilike(like_pattern(q), escape="\\"),
        ))
    return conds


def _status_and_time(f: EventFilters, *, dated_only: bool) -> list:
    conds = []
    if f.statuses:
        conds.append(Event.timestamp_status.in_(f.statuses))
    elif dated_only:
        conds.append(Event.timestamp_status == TimestampStatus.parsed)
    if f.time_from is not None:
        conds.append(Event.occurred_at_utc >= f.time_from)
    if f.time_to is not None:
        conds.append(Event.occurred_at_utc <= f.time_to)
    return conds


def _event_select(*, keep_locator: bool = False):
    heavy = [c for c in _HEAVY if not (keep_locator and c is Event.source_locator)]
    return (
        select(Event, Evidence.evidence_no)
        .outerjoin(Evidence, Evidence.id == Event.evidence_id)
        .options(*[defer(c) for c in heavy])
    )


# ================================================================== extraction
@dataclass
class ExtractOutcome:
    job: Job
    evidence: Evidence
    created: int
    updated: int
    removed: int
    status_counts: dict[str, int]
    warnings: list[str]
    truncated: bool


def _fail_extraction(
    db: Session, job: Job, ev: Evidence, user_id: uuid.UUID, code: str, message: str, status: int
) -> NoReturn:
    job.status = JobStatus.failed
    job.error_code = code
    job.error_message = message[:2000]
    job.finished_at = utcnow()
    db.flush()
    append_custody(
        db, investigation_id=ev.investigation_id, evidence_id=ev.id, action="EVENT_EXTRACTION_FAILED",
        actor_id=user_id,
        details={"evidence": ev.display_id, "job_id": str(job.id), "error_code": code, "message": message[:500]},
    )
    append_audit(
        db, scope=investigation_scope(ev.investigation_id), action="EVIDENCE_EVENT_EXTRACTION_FAILED",
        actor_id=user_id, target_type="evidence", target_id=ev.id,
        details={"evidence": ev.display_id, "job_id": str(job.id), "error_code": code},
    )
    db.commit()
    raise AppError(code, message, status)


def extract_for_evidence(
    db: Session, access: InvestigationAccess, evidence_id: uuid.UUID, ctx: RequestContext
) -> ExtractOutcome:
    _ensure_writable(access.investigation)
    inv_id, user_id = access.investigation.id, access.user.id

    db.execute(select(Investigation.id).where(Investigation.id == inv_id).with_for_update())
    ev = db.execute(
        select(Evidence).where(Evidence.id == evidence_id, Evidence.investigation_id == inv_id).with_for_update()
    ).scalar_one_or_none()
    if ev is None:
        raise not_found("Evidence not found")
    kind = ev.detected_type.value
    if kind not in ("csv", "json", "txt"):
        raise AppError("EXTRACTION_NOT_SUPPORTED", "Events can be extracted from CSV, JSON and text evidence.", 422)
    config = dict(ev.processing_config or {})
    mapping = config.get("event_mapping")
    if not mapping:
        raise conflict("Save a timestamp mapping for this evidence first (PUT .../mapping)")

    storage = get_storage()
    now = utcnow()
    job_config = {"event_mapping": mapping, "has_header": config.get("has_header", True)}
    job = Job(
        evidence_id=ev.id, kind=JobKind.extract_events, status=JobStatus.running, requested_by=user_id,
        attempts=1, started_at=now, processor_name="timeline-extract", processor_version="1",
        config=job_config, config_hash=config_hash(job_config),
    )
    db.add(job)
    db.flush()
    db.refresh(job)

    try:
        sha, size = storage.hash_file(ev.storage_key)
    except FileNotFoundError:
        sha = size = None
    if sha is None:
        status = IntegrityStatus.missing
    elif sha == ev.sha256 and size == ev.size_bytes:
        status = IntegrityStatus.verified
    else:
        status = IntegrityStatus.mismatch
    ev.integrity_status = status
    ev.last_verified_at = now
    job.input_sha256 = sha
    if status != IntegrityStatus.verified:
        if status == IntegrityStatus.missing:
            _fail_extraction(db, job, ev, user_id, "FILE_MISSING",
                             "The stored original could not be found, so no events were extracted.", 409)
        _fail_extraction(
            db, job, ev, user_id, "INTEGRITY_MISMATCH",
            "The stored file no longer matches the hash recorded at upload, so no events were extracted from it. "
            "This alone does not establish how, when or by whom the file changed.", 409,
        )

    try:
        result = extract_events(
            storage.resolve(ev.storage_key), detected_type=kind, filename=ev.original_filename,
            evidence_id=str(ev.id), label=ev.display_id, mapping=mapping, config=config,
        )
    except ExtractionError as exc:
        _fail_extraction(db, job, ev, user_id, exc.code, exc.message, 422)

    existing = {
        key: (eid, no) for key, eid, no in db.execute(
            select(Event.dedupe_key, Event.id, Event.event_no).where(
                Event.evidence_id == ev.id, Event.origin == EventOrigin.extracted
            )
        )
    }
    next_no = (db.scalar(select(func.coalesce(func.max(Event.event_no), 0)).where(Event.investigation_id == inv_id)) or 0) + 1
    inserts: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for e in result.events:
        p = e.parsed
        values = {
            "origin": EventOrigin.extracted, "occurred_at_utc": p.utc,
            "timestamp_status": TimestampStatus(p.status), "original_timestamp_text": p.original_text,
            "original_tz": p.original_tz, "tz_basis": TzBasis(p.tz_basis), "precision": p.precision,
            "timestamp_note": p.reason or p.note, "title": e.title, "description": e.description,
            "evidence_id": ev.id, "job_id": job.id, "source_locator": e.source_locator,
            "raw_record": e.raw_record, "group_key": minute_group_key(str(ev.id), p.utc),
            "dedupe_key": e.dedupe_key,
        }
        seen.add(e.dedupe_key)
        if e.dedupe_key in existing:
            updates.append({"b_id": existing[e.dedupe_key][0], **{f"b_{k}": values[k] for k in _UPDATE_FIELDS}})
        else:
            inserts.append({"investigation_id": inv_id, "event_no": next_no, "created_by": user_id, **values})
            next_no += 1
    stale = [eid for key, (eid, _) in existing.items() if key not in seen]

    db.flush()  # pending ORM changes (job, evidence) must be written before bulk statements
    table = Event.__table__
    for chunk in _chunks(inserts):
        db.execute(insert(table), chunk)
    if updates:
        update_stmt = table.update().where(table.c.id == bindparam("b_id")).values(
            occurred_at_utc=bindparam("b_occurred_at_utc"), timestamp_status=bindparam("b_timestamp_status"),
            original_timestamp_text=bindparam("b_original_timestamp_text"), original_tz=bindparam("b_original_tz"),
            tz_basis=bindparam("b_tz_basis"), precision=bindparam("b_precision"),
            timestamp_note=bindparam("b_timestamp_note"), title=bindparam("b_title"),
            description=bindparam("b_description"), job_id=bindparam("b_job_id"),
            source_locator=bindparam("b_source_locator"), raw_record=bindparam("b_raw_record"),
            group_key=bindparam("b_group_key"), updated_at=func.now(),
        )
        for chunk in _chunks(updates):
            db.execute(update_stmt, chunk)
    for chunk in _chunks(stale):
        db.execute(delete(table).where(table.c.id.in_(chunk)))
    db.expire_all()  # bulk statements bypass the ORM identity map

    created, updated, removed = len(inserts), len(updates), len(stale)
    counts = result.status_counts
    job.status = JobStatus.succeeded
    job.finished_at = utcnow()
    job.summary = {
        "created": created, "updated": updated, "removed": removed, "records": len(result.events),
        "status_counts": counts, "truncated": result.truncated, "warnings": result.warnings[:20],
    }
    db.flush()
    append_custody(
        db, investigation_id=inv_id, evidence_id=ev.id, action="EVENTS_EXTRACTED", actor_id=user_id,
        details={
            "evidence": ev.display_id, "job_id": str(job.id), "processor": "timeline-extract@1",
            "input_sha256": job.input_sha256, "created": created, "updated": updated, "removed": removed,
            "parsed": counts["parsed"], "ambiguous": counts["ambiguous"], "invalid": counts["invalid"],
            "missing": counts["missing"], "truncated": result.truncated,
        },
    )
    append_audit(
        db, scope=investigation_scope(inv_id), action="EVIDENCE_EVENTS_EXTRACTED", actor_id=user_id,
        target_type="evidence", target_id=ev.id, ip=ctx.ip, user_agent=ctx.user_agent,
        details={"evidence": ev.display_id, "created": created, "updated": updated, "removed": removed},
    )
    db.commit()
    return ExtractOutcome(job, ev, created, updated, removed, counts, result.warnings, result.truncated)


# ======================================================================= queries
def list_events(
    db: Session, inv_id: uuid.UUID, params: PageParams, f: EventFilters, include_undated: bool
) -> dict[str, Any]:
    stmt = _event_select().where(*_conditions(inv_id, f), *_status_and_time(f, dated_only=True))
    rows, total = paginate_rows(
        db, stmt.order_by(Event.occurred_at_utc.asc().nulls_last(), Event.event_no), params
    )
    out: dict[str, Any] = {"rows": rows, "total": total, "undated_total": None, "undated": None}
    if include_undated and not f.statuses:
        undated = _event_select().where(*_conditions(inv_id, f), Event.timestamp_status != TimestampStatus.parsed)
        out["undated_total"] = db.scalar(select(func.count()).select_from(undated.order_by(None).subquery())) or 0
        out["undated"] = db.execute(undated.order_by(Event.event_no).limit(UNDATED_PREVIEW)).all()
    return out


def get_event_detail(db: Session, inv_id: uuid.UUID, event_id: uuid.UUID):
    row = db.execute(
        select(Event, Evidence.evidence_no, Evidence.original_filename)
        .outerjoin(Evidence, Evidence.id == Event.evidence_id)
        .where(Event.id == event_id, Event.investigation_id == inv_id)
    ).first()
    if row is None:
        raise not_found("Event not found")
    annotations = db.execute(
        select(EventAnnotation, User.display_name)
        .join(User, User.id == EventAnnotation.author_id)
        .where(EventAnnotation.event_id == event_id)
        .order_by(EventAnnotation.created_at, EventAnnotation.id)
    ).all()
    return row[0], row[1], row[2], annotations


# ================================================================ manual events
def _parse_manual_time(text: str, tz: str | None, date_order: str | None) -> ParsedTimestamp:
    parsed = parse_timestamp(text, TimeConfig(timezone=tz, date_order=date_order))
    if parsed.status != "parsed":
        raise AppError("VALIDATION_ERROR", f"occurred_at: {parsed.reason}", 422,
                       [{"field": "occurred_at", "issue": parsed.reason or parsed.status}])
    if parsed.tz_basis == "assumed_utc":
        issue = "state the time zone: include an offset such as +05:30 or Z, or set timezone"
        raise AppError("VALIDATION_ERROR", f"occurred_at: {issue}", 422, [{"field": "occurred_at", "issue": issue}])
    return parsed


def _check_rights(access: InvestigationAccess, event: Event) -> None:
    if event.created_by != access.user.id and access.member_role != MemberRole.lead:
        raise forbidden("Only the event's author or an investigation lead can do this")


def _get_manual(db: Session, inv_id: uuid.UUID, event_id: uuid.UUID) -> Event:
    event = db.execute(
        select(Event).where(Event.id == event_id, Event.investigation_id == inv_id).with_for_update()
    ).scalar_one_or_none()
    if event is None:
        raise not_found("Event not found")
    if event.origin != EventOrigin.manual:
        raise AppError(
            "EVENT_READ_ONLY",
            "Only manually created events can be changed. Extracted events are derived from evidence; "
            "change the mapping and extract again instead.", 409,
        )
    return event


def create_manual_event(
    db: Session, access: InvestigationAccess, data: ManualEventIn, ctx: RequestContext
) -> tuple[Event, int | None]:
    _ensure_writable(access.investigation)
    inv_id = access.investigation.id
    parsed = _parse_manual_time(data.occurred_at, data.timezone, data.date_order)
    db.execute(select(Investigation.id).where(Investigation.id == inv_id).with_for_update())
    evidence_no = None
    if data.evidence_id is not None:
        evidence_no = db.scalar(
            select(Evidence.evidence_no).where(Evidence.id == data.evidence_id, Evidence.investigation_id == inv_id)
        )
        if evidence_no is None:
            issue = "evidence_id is not an evidence item of this investigation"
            raise AppError("VALIDATION_ERROR", issue, 422, [{"field": "evidence_id", "issue": issue}])
    number = (db.scalar(select(func.coalesce(func.max(Event.event_no), 0)).where(Event.investigation_id == inv_id)) or 0) + 1
    event = Event(
        investigation_id=inv_id, event_no=number, origin=EventOrigin.manual, occurred_at_utc=parsed.utc,
        timestamp_status=TimestampStatus.parsed, original_timestamp_text=parsed.original_text,
        original_tz=parsed.original_tz, tz_basis=TzBasis(parsed.tz_basis), precision=parsed.precision,
        timestamp_note=parsed.note, title=data.title, description=data.description,
        category=data.category, evidence_id=data.evidence_id, created_by=access.user.id,
    )
    db.add(event)
    db.flush()
    db.refresh(event)
    append_audit(
        db, scope=investigation_scope(inv_id), action="EVENT_CREATED", actor_id=access.user.id,
        target_type="event", target_id=event.id, ip=ctx.ip, user_agent=ctx.user_agent,
        details={"event": event.display_id, "title": event.title, "occurred_at": _iso(event.occurred_at_utc)},
    )
    db.commit()
    return event, evidence_no


def update_manual_event(
    db: Session, access: InvestigationAccess, event_id: uuid.UUID, data: ManualEventUpdate, ctx: RequestContext
) -> tuple[Event, int | None]:
    _ensure_writable(access.investigation)
    event = _get_manual(db, access.investigation.id, event_id)
    _check_rights(access, event)
    changes: dict[str, Any] = {}
    if data.title is not None and data.title != event.title:
        changes["title"] = {"from": event.title, "to": data.title}
        event.title = data.title
    if data.description is not None and data.description != event.description:
        changes["description"] = {"from_sha256": sha256_hex(event.description.encode()),
                                  "to_sha256": sha256_hex(data.description.encode())}
        event.description = data.description
    if data.category is not None:
        category = data.category.strip() or None
        if category != event.category:
            changes["category"] = {"from": event.category, "to": category}
            event.category = category
    if data.occurred_at is not None:
        parsed = _parse_manual_time(data.occurred_at, data.timezone, data.date_order)
        if parsed.utc != event.occurred_at_utc:
            changes["occurred_at"] = {"from": _iso(event.occurred_at_utc), "to": _iso(parsed.utc)}
        event.occurred_at_utc = parsed.utc
        event.original_timestamp_text = parsed.original_text
        event.original_tz = parsed.original_tz
        event.tz_basis = TzBasis(parsed.tz_basis)
        event.precision = parsed.precision
        event.timestamp_note = parsed.note
    evidence_no = (
        db.scalar(select(Evidence.evidence_no).where(Evidence.id == event.evidence_id)) if event.evidence_id else None
    )
    if not changes:
        return event, evidence_no
    db.flush()
    append_audit(
        db, scope=investigation_scope(event.investigation_id), action="EVENT_UPDATED", actor_id=access.user.id,
        target_type="event", target_id=event.id, ip=ctx.ip, user_agent=ctx.user_agent,
        details={"event": event.display_id, "changes": changes},
    )
    db.commit()
    db.refresh(event)
    return event, evidence_no


def delete_manual_event(
    db: Session, access: InvestigationAccess, event_id: uuid.UUID, ctx: RequestContext
) -> None:
    _ensure_writable(access.investigation)
    event = _get_manual(db, access.investigation.id, event_id)
    _check_rights(access, event)
    display, title_hash = event.display_id, sha256_hex(event.title.encode())
    db.execute(delete(Event.__table__).where(Event.__table__.c.id == event.id))  # annotations cascade
    db.expire_all()
    append_audit(
        db, scope=investigation_scope(access.investigation.id), action="EVENT_DELETED", actor_id=access.user.id,
        target_type="event", target_id=event_id, ip=ctx.ip, user_agent=ctx.user_agent,
        details={"event": display, "title_sha256": title_hash},
    )
    db.commit()


def add_annotation(
    db: Session, access: InvestigationAccess, event_id: uuid.UUID, body: str, ctx: RequestContext
) -> EventAnnotation:
    _ensure_writable(access.investigation)
    inv_id = access.investigation.id
    event = db.scalar(select(Event).where(Event.id == event_id, Event.investigation_id == inv_id))
    if event is None:
        raise not_found("Event not found")
    note = EventAnnotation(event_id=event.id, author_id=access.user.id, body=body)
    db.add(note)
    db.flush()
    db.refresh(note)
    append_audit(
        db, scope=investigation_scope(inv_id), action="EVENT_ANNOTATED", actor_id=access.user.id,
        target_type="event", target_id=event.id, ip=ctx.ip, user_agent=ctx.user_agent,
        details={"event": event.display_id, "body_sha256": sha256_hex(body.encode())},
    )
    db.commit()
    return note


# ===================================================================== compare
def compare(db: Session, inv_id: uuid.UUID, evidence_ids: list[uuid.UUID], merged_limit: int = 500) -> dict[str, Any]:
    ids = list(dict.fromkeys(evidence_ids))
    if not 2 <= len(ids) <= 6:
        raise AppError("VALIDATION_ERROR", "Select between 2 and 6 different evidence items to compare", 422)
    evidence = {
        e.id: e for e in db.scalars(select(Evidence).where(Evidence.investigation_id == inv_id, Evidence.id.in_(ids)))
    }
    if len(evidence) != len(ids):
        raise not_found("Evidence not found")
    rows = db.execute(
        select(Event.id, Event.evidence_id, Event.occurred_at_utc, Event.timestamp_status, Event.tz_basis, Event.origin)
        .where(Event.investigation_id == inv_id, Event.evidence_id.in_(ids))
    ).all()
    points = [
        EventPoint(str(r.id), str(r.evidence_id), r.occurred_at_utc, r.timestamp_status.value, r.tz_basis.value, r.origin.value)
        for r in rows
    ]
    result = compare_sources(points, [str(i) for i in ids], merged_limit=merged_limit)
    merged_ids = [uuid.UUID(p.id) for p in result.merged]
    by_id = {}
    if merged_ids:
        by_id = {
            e.id: (e, no) for e, no in db.execute(_event_select().where(Event.id.in_(merged_ids)))
        }
    return {
        "result": result, "evidence": evidence,
        "merged": [by_id[i] for i in merged_ids if i in by_id],
    }


# =================================================================== anomalies
def anomalies(
    db: Session, access: InvestigationAccess, evidence_id: uuid.UUID | None
) -> dict[str, Any]:
    inv_id = access.investigation.id
    if evidence_id is not None and db.scalar(
        select(Evidence.id).where(Evidence.id == evidence_id, Evidence.investigation_id == inv_id)
    ) is None:
        raise not_found("Evidence not found")
    stmt = select(
        Event.id, Event.event_no, Event.evidence_id, Event.occurred_at_utc, Event.timestamp_status,
        Event.tz_basis, Event.origin, Event.source_locator,
    ).where(Event.investigation_id == inv_id)
    if evidence_id is not None:
        stmt = stmt.where(Event.evidence_id == evidence_id)
    rows = db.execute(stmt.order_by(Event.evidence_id, Event.event_no).limit(MAX_ANOMALY_POINTS + 1)).all()
    truncated = len(rows) > MAX_ANOMALY_POINTS
    rows = rows[:MAX_ANOMALY_POINTS]

    points: list[EventPoint] = []
    display: dict[str, str] = {}
    for r in rows:
        locator = r.source_locator or {}
        seq = next((locator[k] for k in ("row", "line", "record") if isinstance(locator.get(k), int)), None)
        points.append(EventPoint(
            str(r.id), str(r.evidence_id) if r.evidence_id else None, r.occurred_at_utc,
            r.timestamp_status.value, r.tz_basis.value, r.origin.value, seq,
        ))
        display[str(r.id)] = f"EVT-{r.event_no:04d}"

    checked_at = utcnow()
    found: list[Anomaly] = detect_anomalies(points, now=checked_at)

    evidence_rows = db.execute(
        select(Evidence).where(Evidence.investigation_id == inv_id)
        .order_by(Evidence.evidence_no).limit(500)
    ).scalars().all()
    labels = {str(e.id): e.display_id for e in evidence_rows}
    for ev in evidence_rows:
        if evidence_id is not None and ev.id != evidence_id:
            continue
        if ev.detected_type not in (EvidenceType.pdf, EvidenceType.jpeg, EvidenceType.png):
            continue
        job = _latest_analysis_job(db, ev.id)
        if job is None:
            continue
        meta = _meta_map(db, job.id)
        found += check_metadata_dates(
            evidence_id=str(ev.id), label=ev.display_id, uploaded_at=ev.created_at,
            pdf_creation_iso=(meta.get(("pdf", "creation_date")) or {}).get("iso"),
            pdf_modification_iso=(meta.get(("pdf", "modification_date")) or {}).get("iso"),
            exif_datetime_original=meta.get(("exif", "DateTimeOriginal")),
            exif_offset=meta.get(("exif", "OffsetTimeOriginal")),
        )
    return {
        "anomalies": found, "display": display, "labels": labels, "examined": len(points),
        "truncated": truncated, "checked_at": checked_at, "parameters": asdict(AnomalyParams()),
    }


# ====================================================================== export
def _csv_safe(value: Any) -> str:
    """Neutralise spreadsheet formula injection: cells that start with = + - @ (or tab/CR) are
    prefixed with an apostrophe, the OWASP-recommended defence for CSV exports."""
    text = "" if value is None else str(value)
    return "'" + text if text and text[0] in "=+-@\t\r" else text


def export_events(
    db: Session, access: InvestigationAccess, fmt: str, f: EventFilters, ctx: RequestContext
) -> tuple[bytes, str, str]:
    inv = access.investigation
    conds = [*_conditions(inv.id, f), *_status_and_time(f, dated_only=False)]
    total = db.scalar(select(func.count(Event.id)).where(*conds)) or 0
    if total > MAX_EXPORT_ROWS:
        raise AppError("EXPORT_TOO_LARGE",
                       f"{total:,} events match; exports are limited to {MAX_EXPORT_ROWS:,}. Narrow the filters.", 422)
    rows = db.execute(
        _event_select(keep_locator=True).where(*conds)
        .order_by(Event.occurred_at_utc.asc().nulls_last(), Event.event_no)
    ).all()

    now = utcnow()
    records = []
    per_evidence: dict[uuid.UUID, int] = {}
    for e, evidence_no in rows:
        if e.evidence_id is not None:
            per_evidence[e.evidence_id] = per_evidence.get(e.evidence_id, 0) + 1
        records.append({
            "event_id": e.display_id, "origin": e.origin.value, "occurred_at_utc": _iso(e.occurred_at_utc),
            "timestamp_status": e.timestamp_status.value, "original_timestamp": e.original_timestamp_text,
            "original_timezone": e.original_tz, "tz_basis": e.tz_basis.value, "precision": e.precision,
            "timestamp_note": e.timestamp_note, "title": e.title, "description": e.description,
            "category": e.category, "evidence_id": f"EV-{evidence_no:04d}" if evidence_no is not None else None,
            "source_locator": e.source_locator, "group_key": e.group_key,
        })
    if fmt == "csv":
        buf = io.StringIO(newline="")
        writer = csv.writer(buf, lineterminator="\r\n")
        writer.writerow(EXPORT_COLUMNS)
        for r in records:
            locator = json.dumps(r["source_locator"], sort_keys=True, separators=(",", ":")) if r["source_locator"] else ""
            writer.writerow([
                r["event_id"], r["origin"], r["occurred_at_utc"] or "", r["timestamp_status"],
                _csv_safe(r["original_timestamp"]), _csv_safe(r["original_timezone"]), r["tz_basis"],
                r["precision"], _csv_safe(r["timestamp_note"]), _csv_safe(r["title"]),
                _csv_safe(r["description"]), _csv_safe(r["category"]), r["evidence_id"] or "",
                _csv_safe(locator), _csv_safe(r["group_key"]),
            ])
        content, media, ext = buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", "csv"
    else:
        payload = {
            "investigation": inv.case_number, "exported_at": _iso(now), "filters": f.as_dict(),
            "note": "raw source records are not included; see source_locator and the original evidence",
            "count": len(records), "events": records,
        }
        content, media, ext = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"), "application/json", "json"

    for evidence_id, count in per_evidence.items():
        append_custody(
            db, investigation_id=inv.id, evidence_id=evidence_id, action="EXPORTED", actor_id=access.user.id,
            details={"what": "timeline events", "format": fmt, "events": count},
        )
    append_audit(
        db, scope=investigation_scope(inv.id), action="EVENTS_EXPORTED", actor_id=access.user.id,
        ip=ctx.ip, user_agent=ctx.user_agent, details={"format": fmt, "events": len(records)},
    )
    db.commit()
    return content, media, f"timeline-{inv.case_number}.{ext}"
