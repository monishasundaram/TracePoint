from __future__ import annotations

import json
import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Evidence, EvidenceChunk, EvidenceMetadata, EvidenceProcessingJob, EvidenceStatus,
    IntegrityStatus, JobKind, JobStatus, Presence,
)
from app.processors.common import MetaItem, ProcessingError, ProcessorContext, absent, present
from app.processors.registry import get_processor
from app.services.audit_service import append_audit, investigation_scope
from app.services.custody_service import append_custody
from app.services.evidence_service import MISMATCH_MESSAGE
from app.services.storage import LocalStorage, get_storage
from app.utils.hashing import sha256_hex
from app.utils.time import utcnow

logger = logging.getLogger("tracepoint.processing")

_MAX_ATTEMPTS = 3
_ANALYSIS_KINDS = (JobKind.analyze, JobKind.reprocess)


def config_hash(config: dict[str, Any]) -> str:
    raw = json.dumps(config, sort_keys=True, separators=(",", ":"), default=str)
    return sha256_hex(raw.encode("utf-8"))


# --------------------------------------------------------------------- queue
def claim_next_job(db: Session, worker_id: str) -> uuid.UUID | None:
    """Atomically claim the oldest queued job (safe with several workers: SKIP LOCKED)."""
    job = db.execute(
        select(EvidenceProcessingJob)
        .where(EvidenceProcessingJob.status == JobStatus.queued)
        .order_by(EvidenceProcessingJob.queued_at, EvidenceProcessingJob.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    ).scalar_one_or_none()
    if job is None:
        return None
    now = utcnow()
    job.status = JobStatus.running
    job.locked_by = worker_id
    job.locked_at = now
    job.started_at = now
    job.attempts += 1
    job.error_code = None
    job.error_message = None
    if job.kind in _ANALYSIS_KINDS:
        db.get(Evidence, job.evidence_id).status = EvidenceStatus.processing
    db.commit()
    return job.id


def process_next_job(db: Session, worker_id: str) -> bool:
    """Claim and run one job. Returns False when the queue is empty."""
    job_id = claim_next_job(db, worker_id)
    if job_id is None:
        return False
    try:
        execute_job(db, job_id)
    except Exception:
        logger.exception("job crashed", extra={"request_id": str(job_id)})
        db.rollback()
        try:
            job = db.get(EvidenceProcessingJob, job_id)
            ev = db.get(Evidence, job.evidence_id)
            _fail(db, job, ev, job.requested_by or ev.uploaded_by, "INTERNAL_ERROR",
                  "An unexpected error occurred while processing; see the server log.")
        except Exception:
            logger.exception("could not record the failure of a crashed job")
            db.rollback()
    return True


def run_pending(db: Session, worker_id: str, limit: int = 1000) -> int:
    """Process queued jobs until the queue is empty (used by tests and the CLI worker)."""
    done = 0
    while done < limit and process_next_job(db, worker_id):
        done += 1
    return done


def recover_stale_jobs(
    db: Session, *, stale_after_minutes: int = 30, max_attempts: int = _MAX_ATTEMPTS
) -> int:
    """Jobs left 'running' by a crashed worker are re-queued, or failed after too many attempts."""
    cutoff = utcnow() - timedelta(minutes=stale_after_minutes)
    jobs = list(
        db.scalars(
            select(EvidenceProcessingJob)
            .where(EvidenceProcessingJob.status == JobStatus.running,
                   EvidenceProcessingJob.locked_at < cutoff)
            .with_for_update(skip_locked=True)
        )
    )
    for job in jobs:
        ev = db.get(Evidence, job.evidence_id)
        if job.attempts >= max_attempts:
            _fail(db, job, ev, job.requested_by or ev.uploaded_by, "STALE_JOB",
                  f"The job was abandoned by its worker {job.attempts} times and was not completed.")
        else:
            job.status = JobStatus.queued
            job.locked_by = None
            job.locked_at = None
            job.started_at = None
            if job.kind in _ANALYSIS_KINDS:
                ev.status = EvidenceStatus.queued
            db.commit()
    return len(jobs)


# ----------------------------------------------------------------- execution
def execute_job(db: Session, job_id: uuid.UUID) -> None:
    job = db.get(EvidenceProcessingJob, job_id)
    ev = db.get(Evidence, job.evidence_id)
    actor_id = job.requested_by or ev.uploaded_by
    storage = get_storage()
    if job.kind == JobKind.verify_hash:
        _execute_verify(db, job, ev, actor_id, storage)
    elif job.kind == JobKind.extract_events:
        from app.services.extraction_service import execute_extraction  # lazy: avoids an import cycle

        execute_extraction(db, job, ev, actor_id, storage)
    else:
        _execute_analysis(db, job, ev, actor_id, storage)


def _check_integrity(ev: Evidence, storage: LocalStorage) -> tuple[IntegrityStatus, str | None, int | None]:
    try:
        sha, size = storage.hash_file(ev.storage_key)
    except FileNotFoundError:
        return IntegrityStatus.missing, None, None
    if sha == ev.sha256 and size == ev.size_bytes:
        return IntegrityStatus.verified, sha, size
    return IntegrityStatus.mismatch, sha, size


def _file_metadata(ev: Evidence) -> list[MetaItem]:
    return [
        present("file", "original_filename", ev.original_filename),
        present("file", "detected_type", ev.detected_type.value),
        (present("file", "declared_mime", ev.declared_mime) if ev.declared_mime
         else absent("file", "declared_mime", "the upload carried no MIME type")),
        present("file", "size_bytes", ev.size_bytes),
        present("file", "sha256", ev.sha256),
        present("file", "uploaded_at", ev.created_at.isoformat()),
        absent("file", "original_modified_time",
               "browsers do not send a file's original timestamps with an upload, so the server cannot know them"),
    ]


def _execute_analysis(
    db: Session, job: EvidenceProcessingJob, ev: Evidence, actor_id: uuid.UUID, storage: LocalStorage
) -> None:
    status, actual_sha, actual_size = _check_integrity(ev, storage)
    ev.integrity_status = status
    ev.last_verified_at = utcnow()
    if status != IntegrityStatus.verified:
        if status == IntegrityStatus.missing:
            code, message = "FILE_MISSING", "The stored original could not be found, so nothing was processed."
        else:
            code, message = "INTEGRITY_MISMATCH", f"{MISMATCH_MESSAGE} The file was not processed."
        _fail(db, job, ev, actor_id, code, message,
              extra={"expected_sha256": ev.sha256, "actual_sha256": actual_sha})
        return

    ctx = ProcessorContext(
        filename=ev.original_filename, detected_type=ev.detected_type.value,
        size_bytes=ev.size_bytes, sha256=ev.sha256, config=dict(ev.processing_config or {}),
    )
    try:
        processor = get_processor(ctx.detected_type)
        result = processor.process(storage.resolve(ev.storage_key), ctx)
    except ProcessingError as exc:
        _fail(db, job, ev, actor_id, exc.code, exc.message, unsupported=exc.unsupported)
        return
    except Exception:
        logger.exception("processor crashed", extra={"request_id": str(job.id)})
        _fail(db, job, ev, actor_id, "PROCESSOR_ERROR",
              "An unexpected error occurred while processing this file; see the server log.")
        return
    _persist_success(db, job, ev, actor_id, storage, processor, ctx, result, actual_sha)


def _persist_success(db, job, ev, actor_id, storage, processor, ctx, result, input_sha) -> None:
    inv_id, ev_id, job_id = ev.investigation_id, ev.id, job.id
    display_id = ev.display_id

    seen: set[tuple[str, str]] = set()
    meta_rows: list[EvidenceMetadata] = []
    for item in _file_metadata(ev) + result.metadata:
        key = (item.namespace, item.key)
        if key in seen:
            continue
        seen.add(key)
        meta_rows.append(EvidenceMetadata(
            evidence_id=ev_id, job_id=job_id, namespace=item.namespace, key=item.key,
            presence=Presence(item.presence), value=item.value,
        ))
    chunk_rows = [
        EvidenceChunk(evidence_id=ev_id, job_id=job_id, chunk_index=i, locator=c.locator, content=c.content)
        for i, c in enumerate(result.chunks)
    ]

    written: list[str] = []
    try:
        for derived in result.derived:
            key = storage.derived_key(inv_id, ev_id, job_id, derived.name)
            storage.write_derived(key, derived.data)
            written.append(key)
        db.add_all(meta_rows)
        db.add_all(chunk_rows)
        db.flush()

        job.status = JobStatus.succeeded
        job.processor_name = processor.name
        job.processor_version = processor.version
        job.config = dict(ctx.config)
        job.config_hash = config_hash(ctx.config)
        job.input_sha256 = input_sha
        job.finished_at = utcnow()
        job.summary = {
            "metadata_rows": len(meta_rows),
            "chunks": len(chunk_rows),
            "derived": [{"name": d.name, "mime": d.mime, "bytes": len(d.data)} for d in result.derived],
            "warnings": result.warnings[:20],
            **result.summary,
        }
        ev.status = EvidenceStatus.processed
        db.flush()

        append_custody(
            db, investigation_id=inv_id, evidence_id=ev_id, action="PROCESSED", actor_id=actor_id,
            details={
                "evidence": display_id, "job_id": str(job_id),
                "processor": f"{processor.name}@{processor.version}", "input_sha256": input_sha,
                "metadata_rows": len(meta_rows), "chunks": len(chunk_rows),
                "warnings": len(result.warnings),
            },
        )
        append_audit(
            db, scope=investigation_scope(inv_id), action="EVIDENCE_PROCESSED", actor_id=actor_id,
            target_type="evidence", target_id=ev_id,
            details={"evidence": display_id, "job_id": str(job_id)},
        )
        db.commit()
    except Exception:
        logger.exception("could not save processing results", extra={"request_id": str(job_id)})
        db.rollback()
        for key in written:
            storage.delete_derived(key)
        _fail(db, db.get(EvidenceProcessingJob, job_id), db.get(Evidence, ev_id), actor_id,
              "PERSIST_ERROR", "The extracted results could not be saved; see the server log.")


def _fail(
    db: Session, job: EvidenceProcessingJob, ev: Evidence, actor_id: uuid.UUID, code: str,
    message: str, *, unsupported: bool = False, extra: dict[str, Any] | None = None,
) -> None:
    job.status = JobStatus.failed
    job.error_code = code
    job.error_message = message[:2000]
    job.finished_at = utcnow()
    if job.kind in _ANALYSIS_KINDS:
        ev.status = EvidenceStatus.unsupported if unsupported else EvidenceStatus.failed
    db.flush()
    details: dict[str, Any] = {
        "evidence": ev.display_id, "job_id": str(job.id), "error_code": code, "message": message[:500],
    }
    if extra:
        details.update(extra)
    append_custody(db, investigation_id=ev.investigation_id, evidence_id=ev.id,
                   action="PROCESSING_FAILED", actor_id=actor_id, details=details)
    append_audit(
        db, scope=investigation_scope(ev.investigation_id), action="EVIDENCE_PROCESSING_FAILED",
        actor_id=actor_id, target_type="evidence", target_id=ev.id,
        details={"evidence": ev.display_id, "job_id": str(job.id), "error_code": code},
    )
    db.commit()


def _execute_verify(
    db: Session, job: EvidenceProcessingJob, ev: Evidence, actor_id: uuid.UUID, storage: LocalStorage
) -> None:
    status, actual_sha, actual_size = _check_integrity(ev, storage)
    ev.integrity_status = status
    ev.last_verified_at = utcnow()
    job.status = JobStatus.succeeded
    job.processor_name = "integrity"
    job.processor_version = "1"
    job.input_sha256 = actual_sha
    job.finished_at = utcnow()
    job.summary = {"result": status.value}
    db.flush()
    append_custody(
        db, investigation_id=ev.investigation_id, evidence_id=ev.id, action="HASH_VERIFIED",
        actor_id=actor_id,
        details={
            "evidence": ev.display_id, "result": status.value, "via": "verify-all",
            "job_id": str(job.id), "expected_sha256": ev.sha256, "actual_sha256": actual_sha,
            "expected_size": ev.size_bytes, "actual_size": actual_size,
        },
    )
    append_audit(
        db, scope=investigation_scope(ev.investigation_id), action="EVIDENCE_VERIFIED",
        actor_id=actor_id, target_type="evidence", target_id=ev.id,
        details={"evidence": ev.display_id, "result": status.value, "via": "verify-all"},
    )
    db.commit()