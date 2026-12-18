from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.errors import AppError, conflict, not_found
from app.core.pagination import PageParams, paginate, paginate_rows
from app.models import (
    Evidence, EvidenceChunk, EvidenceMetadata, EvidenceProcessingJob as Job, EvidenceStatus,
    EvidenceType, Investigation, InvestigationStatus, JobKind, JobStatus, Presence,
)
from app.schemas.analysis import EventMapping
from app.security.permissions import InvestigationAccess
from app.services.audit_service import append_audit, investigation_scope
from app.services.custody_service import append_custody
from app.services.storage import get_storage

_ANALYSIS_KINDS = (JobKind.analyze, JobKind.reprocess)
_PREVIEW_TYPES = (EvidenceType.jpeg, EvidenceType.png)


def _get_evidence(db: Session, inv_id: uuid.UUID, evidence_id: uuid.UUID) -> Evidence:
    ev = db.scalar(
        select(Evidence).where(Evidence.id == evidence_id, Evidence.investigation_id == inv_id)
    )
    if ev is None:
        raise not_found("Evidence not found")
    return ev


def _latest_analysis_job(db: Session, evidence_id: uuid.UUID) -> Job | None:
    return db.scalar(
        select(Job)
        .where(Job.evidence_id == evidence_id, Job.status == JobStatus.succeeded,
               Job.kind.in_(_ANALYSIS_KINDS))
        .order_by(Job.finished_at.desc(), Job.id)
        .limit(1)
    )


def _meta_map(db: Session, job_id: uuid.UUID) -> dict[tuple[str, str], Any]:
    rows = db.execute(
        select(EvidenceMetadata.namespace, EvidenceMetadata.key, EvidenceMetadata.value).where(
            EvidenceMetadata.job_id == job_id, EvidenceMetadata.presence == Presence.present
        )
    ).all()
    return {(ns, key): value for ns, key, value in rows}


def _ensure_writable(inv: Investigation) -> None:
    if inv.status == InvestigationStatus.archived:
        raise conflict("Investigation is archived; unarchive it first")


# --------------------------------------------------------------------- jobs
def queue_analysis(
    db: Session, access: InvestigationAccess, evidence_id: uuid.UUID, ctx: RequestContext
) -> tuple[Job, Evidence]:
    _ensure_writable(access.investigation)
    inv_id = access.investigation.id
    ev = db.execute(  # row lock: two simultaneous requests cannot both queue a job
        select(Evidence)
        .where(Evidence.id == evidence_id, Evidence.investigation_id == inv_id)
        .with_for_update()
    ).scalar_one_or_none()
    if ev is None:
        raise not_found("Evidence not found")

    active = db.scalar(
        select(func.count()).select_from(Job).where(
            Job.evidence_id == ev.id, Job.kind.in_(_ANALYSIS_KINDS),
            Job.status.in_((JobStatus.queued, JobStatus.running)),
        )
    )
    if active:
        raise conflict("An analysis is already queued or running for this evidence")
    done = db.scalar(
        select(func.count()).select_from(Job).where(
            Job.evidence_id == ev.id, Job.kind.in_(_ANALYSIS_KINDS), Job.status == JobStatus.succeeded
        )
    )
    kind = JobKind.reprocess if done else JobKind.analyze

    job = Job(evidence_id=ev.id, kind=kind, status=JobStatus.queued, requested_by=access.user.id)
    db.add(job)
    ev.status = EvidenceStatus.queued
    db.flush()
    db.refresh(job)
    append_custody(
        db, investigation_id=inv_id, evidence_id=ev.id, action="ANALYSIS_QUEUED",
        actor_id=access.user.id,
        details={"evidence": ev.display_id, "job_id": str(job.id), "kind": kind.value},
    )
    append_audit(
        db, scope=investigation_scope(inv_id), action="EVIDENCE_ANALYSIS_QUEUED",
        actor_id=access.user.id, target_type="evidence", target_id=ev.id, ip=ctx.ip,
        user_agent=ctx.user_agent, details={"evidence": ev.display_id, "kind": kind.value},
    )
    db.commit()
    return job, ev


def list_jobs(
    db: Session, inv_id: uuid.UUID, params: PageParams, *,
    evidence_id: uuid.UUID | None = None, status: JobStatus | None = None, kind: JobKind | None = None,
):
    if evidence_id is not None:
        _get_evidence(db, inv_id, evidence_id)
    stmt = (
        select(Job, Evidence.evidence_no)
        .join(Evidence, Evidence.id == Job.evidence_id)
        .where(Evidence.investigation_id == inv_id)
    )
    if evidence_id is not None:
        stmt = stmt.where(Job.evidence_id == evidence_id)
    if status is not None:
        stmt = stmt.where(Job.status == status)
    if kind is not None:
        stmt = stmt.where(Job.kind == kind)
    return paginate_rows(db, stmt.order_by(Job.queued_at.desc(), Job.id), params)


def verify_all(db: Session, access: InvestigationAccess, ctx: RequestContext) -> int:
    inv_id = access.investigation.id
    db.execute(select(Investigation.id).where(Investigation.id == inv_id).with_for_update())
    evidence_ids = list(db.scalars(select(Evidence.id).where(Evidence.investigation_id == inv_id)))
    pending = set(
        db.scalars(
            select(Job.evidence_id).where(
                Job.kind == JobKind.verify_hash,
                Job.status.in_((JobStatus.queued, JobStatus.running)),
                Job.evidence_id.in_(evidence_ids),
            )
        )
    ) if evidence_ids else set()
    queued = 0
    for eid in evidence_ids:
        if eid in pending:
            continue
        db.add(Job(evidence_id=eid, kind=JobKind.verify_hash, status=JobStatus.queued,
                   requested_by=access.user.id))
        queued += 1
    append_audit(
        db, scope=investigation_scope(inv_id), action="EVIDENCE_VERIFY_ALL_QUEUED",
        actor_id=access.user.id, ip=ctx.ip, user_agent=ctx.user_agent, details={"count": queued},
    )
    db.commit()
    return queued


# ------------------------------------------------------------ extracted data
def get_metadata(db: Session, inv_id: uuid.UUID, evidence_id: uuid.UUID):
    ev = _get_evidence(db, inv_id, evidence_id)
    job = _latest_analysis_job(db, ev.id)
    rows: list[EvidenceMetadata] = []
    if job is not None:
        rows = list(
            db.scalars(
                select(EvidenceMetadata)
                .where(EvidenceMetadata.job_id == job.id)
                .order_by(EvidenceMetadata.namespace, EvidenceMetadata.key)
            )
        )
    return ev, job, rows


def list_chunks(
    db: Session, inv_id: uuid.UUID, evidence_id: uuid.UUID, params: PageParams, q: str | None
):
    ev = _get_evidence(db, inv_id, evidence_id)
    job = _latest_analysis_job(db, ev.id)
    if job is None:
        return [], 0
    stmt = select(EvidenceChunk).where(EvidenceChunk.job_id == job.id)
    if q and q.strip():
        stmt = stmt.where(
            EvidenceChunk.search_vector.op("@@", is_comparison=True)(
                func.plainto_tsquery("simple", q.strip())
            )
        )
    return paginate(db, stmt.order_by(EvidenceChunk.chunk_index), params)


def get_columns(db: Session, inv_id: uuid.UUID, evidence_id: uuid.UUID) -> dict[str, Any]:
    ev = _get_evidence(db, inv_id, evidence_id)
    job = _latest_analysis_job(db, ev.id)
    meta = _meta_map(db, job.id) if job else {}
    kind = ev.detected_type.value
    columns: list[str] = []
    candidates: list[dict[str, Any]] = []
    paths: list[dict[str, Any]] = []
    notes: list[str] = []
    if kind == "csv":
        columns = meta.get(("csv", "columns"), [])
        candidates = meta.get(("csv", "timestamp_candidates"), [])
    elif kind == "json":
        columns = [k["key"] for k in meta.get(("json", "record_keys"), [])]
        candidates = meta.get(("json", "timestamp_candidates"), [])
        paths = meta.get(("json", "record_path_candidates"), [])
    elif kind == "txt":
        candidates = meta.get(("text", "timestamp_patterns"), [])
        notes.append("For text evidence, choose one of the detected timestamp patterns as the timestamp field.")
    if job is None:
        notes.append("This evidence has not been analysed yet.")
    return {
        "evidence_id": ev.id, "detected_type": ev.detected_type, "analysed": job is not None,
        "mapping_supported": kind in ("csv", "json", "txt"), "columns": columns,
        "timestamp_candidates": candidates, "record_path_candidates": paths,
        "current_mapping": (ev.processing_config or {}).get("event_mapping"), "notes": notes,
    }


def _field_known(name: str, known: set[str], allow_dotted: bool) -> bool:
    if name in known:
        return True
    return allow_dotted and "." in name and name.split(".", 1)[0] in known


def _bad_field(field: str, issue: str) -> AppError:
    return AppError("VALIDATION_ERROR", issue, 422, [{"field": field, "issue": issue}])


def set_mapping(
    db: Session, access: InvestigationAccess, evidence_id: uuid.UUID, mapping: EventMapping,
    ctx: RequestContext,
) -> tuple[dict[str, Any], list[str]]:
    """Stores the investigator's timestamp mapping. No events are extracted here; the timeline
    phase reads this mapping."""
    _ensure_writable(access.investigation)
    inv_id = access.investigation.id
    ev = db.execute(
        select(Evidence).where(Evidence.id == evidence_id, Evidence.investigation_id == inv_id)
        .with_for_update()
    ).scalar_one_or_none()
    if ev is None:
        raise not_found("Evidence not found")
    kind = ev.detected_type.value
    if kind not in ("csv", "json", "txt"):
        raise AppError(
            "MAPPING_NOT_SUPPORTED",
            "Timestamp mapping is available for CSV, JSON and text evidence.", 422,
        )
    job = _latest_analysis_job(db, ev.id)
    if job is None:
        raise conflict("Analyse this evidence first so its columns are known")
    meta = _meta_map(db, job.id)

    if kind == "csv":
        known = set(meta.get(("csv", "columns"), []))
        candidates = meta.get(("csv", "timestamp_candidates"), [])
        candidate_key, dotted = "column", False
        if mapping.record_path is not None:
            raise _bad_field("record_path", "record_path applies to JSON evidence only")
    elif kind == "txt":
        # For text evidence the "field" is the detected timestamp pattern (iso8601, syslog_no_year, ...).
        patterns = meta.get(("text", "timestamp_patterns"), [])
        candidates = [
            {"kind": p["kind"], "ambiguous": p["kind"] in ("syslog_no_year", "slash_date_time"),
             "timezone_info": "explicit" if p["kind"] == "epoch_seconds_prefix" else "none"}
            for p in patterns
        ]
        known = {p["kind"] for p in patterns}
        candidate_key, dotted = "kind", False
        for label, given in (("title_field", mapping.title_field),
                             ("description_fields", mapping.description_fields),
                             ("record_path", mapping.record_path)):
            if given:
                raise _bad_field(label, f"{label} does not apply to text evidence")
    else:
        candidates = meta.get(("json", "timestamp_candidates"), [])
        known = {k["key"] for k in meta.get(("json", "record_keys"), [])} | {c["field"] for c in candidates}
        candidate_key, dotted = "field", True
        pointers = {p["pointer"] for p in meta.get(("json", "record_path_candidates"), [])}
        if mapping.record_path is not None and mapping.record_path not in pointers:
            options = sorted(pointers) or "none: the records are at the top level"
            raise _bad_field("record_path", f"unknown record path. Available: {options}")

    shown = sorted(known)[:30]
    if not _field_known(mapping.timestamp_field, known, dotted):
        raise _bad_field("timestamp_field", f"unknown field '{mapping.timestamp_field}'. Known fields: {shown}")
    for name, label in [(mapping.title_field, "title_field"), *[(n, "description_fields") for n in mapping.description_fields]]:
        if name is not None and not _field_known(name, known, dotted):
            raise _bad_field(label, f"unknown field '{name}'. Known fields: {shown}")

    candidate = next((c for c in candidates if c.get(candidate_key) == mapping.timestamp_field), None)
    notes: list[str] = []
    if candidate is None:
        notes.append("This field was not detected as a timestamp (fewer than 80% of sampled values "
                     "looked like dates). Check that it is the right one.")
    else:
        if candidate["kind"] == "syslog_no_year":
            if mapping.assume_year is None:
                raise _bad_field(
                    "assume_year",
                    "assume_year is required: these timestamps record no year (for example syslog lines).",
                )
        elif candidate["ambiguous"] and mapping.date_order is None:
            raise _bad_field(
                "date_order",
                "date_order is required: these dates are ambiguous (day/month order cannot be known "
                "from the values). Choose 'dmy', 'mdy' or 'ymd'.",
            )
    is_epoch = candidate is not None and candidate["kind"].startswith("epoch")
    if not is_epoch and mapping.timezone is None and (candidate is None or candidate["timezone_info"] != "explicit"):
        notes.append("Timestamps without a time zone in the data will be treated as UTC and flagged on every extracted event.")

    config = dict(ev.processing_config or {})
    config["event_mapping"] = mapping.model_dump()
    ev.processing_config = config
    db.flush()
    append_audit(
        db, scope=investigation_scope(inv_id), action="EVIDENCE_MAPPING_UPDATED",
        actor_id=access.user.id, target_type="evidence", target_id=ev.id, ip=ctx.ip,
        user_agent=ctx.user_agent, details={"evidence": ev.display_id, "mapping": mapping.model_dump()},
    )
    db.commit()
    return config["event_mapping"], notes


def get_preview_path(db: Session, inv_id: uuid.UUID, evidence_id: uuid.UUID):
    ev = _get_evidence(db, inv_id, evidence_id)
    no_preview = AppError("NO_PREVIEW", "No preview is available for this evidence", 404)
    if ev.detected_type not in _PREVIEW_TYPES:
        raise no_preview
    job = _latest_analysis_job(db, ev.id)
    if job is None or not any(d.get("name") == "preview.jpg" for d in (job.summary or {}).get("derived", [])):
        raise no_preview
    storage = get_storage()
    path = storage.resolve(storage.derived_key(inv_id, ev.id, job.id, "preview.jpg"))
    if not path.is_file():
        raise no_preview
    return path