from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import RequestContext
from app.core.errors import AppError, conflict, not_found
from app.core.pagination import PageParams, paginate_rows
from app.models import (
    ChainOfCustody, Evidence, EvidenceCategory, EvidenceProcessingJob, EvidenceStatus,
    EvidenceType, IntegrityStatus, Investigation, InvestigationStatus, JobKind, JobStatus, User,
)
from app.schemas.evidence import EvidenceUpdate
from app.schemas.investigation import normalize_tags
from app.security.hashchain import ChainVerification
from app.security.permissions import InvestigationAccess
from app.security.upload_validation import UploadRejected, safe_display_filename, validate_upload
from app.services.audit_service import append_audit, investigation_scope
from app.services.custody_service import append_custody, verify_custody_chain
from app.services.storage import LocalStorage, get_storage
from app.utils.hashing import sha256_hex
from app.utils.text import like_pattern
from app.utils.time import utcnow

logger = logging.getLogger("tracepoint.evidence")

_CHUNK = 1024 * 1024
_EV_NO = re.compile(r"^ev-?(\d{1,9})$", re.IGNORECASE)
_HEX_QUERY = re.compile(r"^[0-9a-fA-F]{6,64}$")
_CATEGORY_BY_TYPE = {
    "pdf": EvidenceCategory.document,
    "txt": EvidenceCategory.document,
    "csv": EvidenceCategory.structured_data,
    "json": EvidenceCategory.structured_data,
    "jpeg": EvidenceCategory.image,
    "png": EvidenceCategory.image,
}

MISMATCH_MESSAGE = (
    "The current content differs from the hash recorded at upload. This alone does not "
    "establish how, when or by whom the file changed, or whether the change was intentional."
)


@dataclass
class IncomingFile:
    filename: str | None
    content_type: str | None
    stream: BinaryIO


@dataclass
class UploadOutcome:
    filename: str
    evidence: Evidence | None = None
    code: str | None = None
    message: str | None = None
    warnings: list[str] = field(default_factory=list)
    existing_evidence_id: uuid.UUID | None = None


@dataclass
class VerifyResult:
    evidence: Evidence
    result: IntegrityStatus
    expected_sha256: str
    actual_sha256: str | None
    expected_size: int
    actual_size: int | None
    verified_at: datetime
    message: str


def parse_tags(raw: str) -> list[str]:
    try:
        return normalize_tags(raw.split(",")) or []
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), 422, [{"field": "tags", "issue": str(exc)}])


def _ensure_writable(inv: Investigation) -> None:
    if inv.status == InvestigationStatus.archived:
        raise conflict("Investigation is archived; unarchive it first")


# ------------------------------------------------------------------- upload
def _spool(stream: BinaryIO, temp: Path, max_bytes: int) -> tuple[int, str]:
    """Stream to a temp file while hashing; enforces the per-file size limit as it goes."""
    digest = hashlib.sha256()
    size = 0
    with temp.open("wb") as out:
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise UploadRejected(
                    "FILE_TOO_LARGE",
                    f"File exceeds the {max_bytes // (1024 * 1024)} MB per-file limit",
                    status_code=413,
                )
            digest.update(chunk)
            out.write(chunk)
    return size, digest.hexdigest()


def _find_original(db: Session, inv_id: uuid.UUID, sha256: str) -> Evidence | None:
    return db.scalar(
        select(Evidence)
        .where(Evidence.investigation_id == inv_id, Evidence.sha256 == sha256)
        .order_by(Evidence.evidence_no)
        .limit(1)
    )


def _duplicate_error(existing: Evidence) -> UploadRejected:
    return UploadRejected(
        "DUPLICATE_EVIDENCE",
        f"An identical file already exists in this investigation as {existing.display_id}. "
        "Upload with allow_duplicate=true to record it anyway.",
        status_code=409,
        extra={"existing_evidence_id": existing.id},
    )


def _cleanup_blob(db: Session, storage: LocalStorage, key: str | None, created: bool) -> None:
    if not created or key is None:
        return
    try:
        referenced = db.scalar(
            select(func.count()).select_from(Evidence).where(Evidence.storage_key == key)
        )
        if not referenced:
            storage.delete_original(key)
    except Exception:  # never mask the original error
        logger.exception("could not clean up orphaned blob", extra={"path": key})


def upload_files(
    db: Session,
    access: InvestigationAccess,
    files: list[IncomingFile],
    *,
    description: str,
    tags: list[str],
    allow_duplicate: bool,
    ctx: RequestContext,
) -> list[UploadOutcome]:
    settings = get_settings()
    _ensure_writable(access.investigation)
    if not files:
        raise AppError("VALIDATION_ERROR", "No files were uploaded", 422)
    if len(files) > settings.max_files_per_request:
        raise AppError(
            "VALIDATION_ERROR",
            f"At most {settings.max_files_per_request} files can be uploaded per request",
            422,
        )
    storage = get_storage()
    return [
        _store_one(db, access, storage, f, description, tags, allow_duplicate, ctx) for f in files
    ]


def _store_one(
    db: Session,
    access: InvestigationAccess,
    storage: LocalStorage,
    incoming: IncomingFile,
    description: str,
    tags: list[str],
    allow_duplicate: bool,
    ctx: RequestContext,
) -> UploadOutcome:
    settings = get_settings()
    inv_id = access.investigation.id
    user_id = access.user.id
    display_name = safe_display_filename(incoming.filename)
    temp = storage.new_temp_path()
    key: str | None = None
    created_blob = False

    try:
        size, sha = _spool(incoming.stream, temp, settings.max_upload_bytes)
        validated = validate_upload(display_name, incoming.content_type, temp, size)

        # Fast path without locking; re-checked below under the lock to close the race.
        existing = _find_original(db, inv_id, sha)
        if existing is not None and not allow_duplicate:
            raise _duplicate_error(existing)

        # Serialise numbering and the custody/audit chains for this investigation.
        db.execute(select(Investigation.id).where(Investigation.id == inv_id).with_for_update())
        existing = _find_original(db, inv_id, sha)
        if existing is not None and not allow_duplicate:
            raise _duplicate_error(existing)

        number = (
            db.scalar(
                select(func.coalesce(func.max(Evidence.evidence_no), 0)).where(
                    Evidence.investigation_id == inv_id
                )
            )
            or 0
        ) + 1

        if existing is None:
            key = storage.original_key(inv_id, sha)
            created_blob = storage.commit_original(temp, key)
        else:
            key = existing.storage_key  # duplicate: shares the stored blob, nothing new on disk

        ev = Evidence(
            investigation_id=inv_id,
            evidence_no=number,
            original_filename=display_name,
            declared_mime=(incoming.content_type or "")[:255] or None,
            detected_type=EvidenceType(validated.detected_type),
            size_bytes=size,
            sha256=sha,
            storage_key=key,
            duplicate_of_id=existing.id if existing is not None else None,
            description=description,
            category=_CATEGORY_BY_TYPE[validated.detected_type],
            tags=list(tags),
            status=EvidenceStatus.uploaded if existing is not None else EvidenceStatus.queued,
            uploaded_by=user_id,
        )
        db.add(ev)
        db.flush()
        db.refresh(ev)

        if existing is None:
            db.add(
                EvidenceProcessingJob(
                    evidence_id=ev.id, kind=JobKind.analyze, status=JobStatus.queued,
                    requested_by=user_id,
                )
            )
            db.flush()

        append_custody(
            db, investigation_id=inv_id, evidence_id=ev.id, action="UPLOADED", actor_id=user_id,
            details={
                "evidence": ev.display_id,
                "original_filename": display_name,
                "detected_type": validated.detected_type,
                "size_bytes": size,
                "sha256": sha,
                "duplicate_of": existing.display_id if existing is not None else None,
                "warnings": validated.warnings,
            },
        )
        append_audit(
            db, scope=investigation_scope(inv_id), action="EVIDENCE_UPLOADED", actor_id=user_id,
            target_type="evidence", target_id=ev.id, ip=ctx.ip, user_agent=ctx.user_agent,
            details={"evidence": ev.display_id, "sha256": sha, "size_bytes": size},
        )
        db.commit()
        return UploadOutcome(filename=display_name, evidence=ev, warnings=validated.warnings)

    except UploadRejected as exc:
        db.rollback()  # releases the investigation row lock if it was taken
        return UploadOutcome(
            filename=display_name, code=exc.code, message=exc.message,
            existing_evidence_id=exc.extra.get("existing_evidence_id"),
        )
    except Exception:
        db.rollback()
        _cleanup_blob(db, storage, key, created_blob)
        raise
    finally:
        storage.discard_temp(temp)


# ------------------------------------------------------------------- queries
def _get(db: Session, inv_id: uuid.UUID, evidence_id: uuid.UUID) -> tuple[Evidence, str | None]:
    row = db.execute(
        select(Evidence, User.display_name)
        .join(User, User.id == Evidence.uploaded_by)
        .where(Evidence.id == evidence_id, Evidence.investigation_id == inv_id)
    ).first()
    if row is None:
        raise not_found("Evidence not found")
    return row[0], row[1]


def list_evidence(
    db: Session,
    inv_id: uuid.UUID,
    params: PageParams,
    *,
    type_filter: EvidenceType | None,
    status_filter: EvidenceStatus | None,
    integrity: IntegrityStatus | None,
    category: EvidenceCategory | None,
    tag: str | None,
    q: str | None,
    uploaded_by: uuid.UUID | None,
):
    stmt = (
        select(Evidence, User.display_name)
        .join(User, User.id == Evidence.uploaded_by)
        .where(Evidence.investigation_id == inv_id)
    )
    if type_filter is not None:
        stmt = stmt.where(Evidence.detected_type == type_filter)
    if status_filter is not None:
        stmt = stmt.where(Evidence.status == status_filter)
    if integrity is not None:
        stmt = stmt.where(Evidence.integrity_status == integrity)
    if category is not None:
        stmt = stmt.where(Evidence.category == category)
    if uploaded_by is not None:
        stmt = stmt.where(Evidence.uploaded_by == uploaded_by)
    if tag:
        stmt = stmt.where(Evidence.tags.contains([tag.strip().lower()]))
    if q:
        q = q.strip()
        conditions = [
            Evidence.search_vector.op("@@", is_comparison=True)(func.plainto_tsquery("simple", q)),
            Evidence.original_filename.ilike(like_pattern(q), escape="\\"),
        ]
        match = _EV_NO.match(q)
        if match:
            conditions.append(Evidence.evidence_no == int(match.group(1)))
        if _HEX_QUERY.match(q):
            conditions.append(Evidence.sha256.like(q.lower() + "%"))
        stmt = stmt.where(or_(*conditions))
    return paginate_rows(db, stmt.order_by(Evidence.evidence_no), params)


def view_evidence(
    db: Session, access: InvestigationAccess, evidence_id: uuid.UUID
) -> tuple[Evidence, str | None]:
    """Reading an evidence record is itself a custody event."""
    ev, uploader = _get(db, access.investigation.id, evidence_id)
    append_custody(
        db, investigation_id=ev.investigation_id, evidence_id=ev.id, action="ACCESSED",
        actor_id=access.user.id, details={"evidence": ev.display_id, "sha256": ev.sha256},
    )
    db.commit()
    return ev, uploader


def update_evidence(
    db: Session,
    access: InvestigationAccess,
    evidence_id: uuid.UUID,
    data: EvidenceUpdate,
    ctx: RequestContext,
) -> tuple[Evidence, str | None]:
    """Only descriptive fields can change. The file and its hash are never touched."""
    _ensure_writable(access.investigation)
    ev, uploader = _get(db, access.investigation.id, evidence_id)

    changes: dict[str, Any] = {}
    if data.description is not None and data.description != ev.description:
        changes["description"] = {
            "from_sha256": sha256_hex(ev.description.encode()),
            "to_sha256": sha256_hex(data.description.encode()),
        }
        ev.description = data.description
    if data.tags is not None and data.tags != list(ev.tags):
        changes["tags"] = {"from": list(ev.tags), "to": data.tags}
        ev.tags = data.tags
    if data.category is not None and data.category != ev.category:
        changes["category"] = {"from": ev.category.value, "to": data.category.value}
        ev.category = data.category

    if not changes:
        return ev, uploader
    db.flush()
    append_audit(
        db, scope=investigation_scope(ev.investigation_id), action="EVIDENCE_UPDATED",
        actor_id=access.user.id, target_type="evidence", target_id=ev.id, ip=ctx.ip,
        user_agent=ctx.user_agent, details={"evidence": ev.display_id, "changes": changes},
    )
    db.commit()
    db.refresh(ev)
    return ev, uploader


def prepare_download(
    db: Session, access: InvestigationAccess, evidence_id: uuid.UUID
) -> tuple[Path, str]:
    ev, _ = _get(db, access.investigation.id, evidence_id)
    path = get_storage().resolve(ev.storage_key)
    if not path.is_file():
        raise AppError(
            "EVIDENCE_FILE_MISSING",
            "The stored original could not be found. Run an integrity verification.",
            404,
        )
    append_custody(
        db, investigation_id=ev.investigation_id, evidence_id=ev.id, action="DOWNLOADED",
        actor_id=access.user.id,
        details={"evidence": ev.display_id, "sha256": ev.sha256, "size_bytes": ev.size_bytes},
    )
    db.commit()
    return path, ev.original_filename


# ---------------------------------------------------------------- integrity
def verify_evidence(
    db: Session, access: InvestigationAccess, evidence_id: uuid.UUID, ctx: RequestContext
) -> VerifyResult:
    ev, _ = _get(db, access.investigation.id, evidence_id)

    actual_sha: str | None = None
    actual_size: int | None = None
    try:
        actual_sha, actual_size = get_storage().hash_file(ev.storage_key)
    except FileNotFoundError:
        pass

    if actual_sha is None:
        result = IntegrityStatus.missing
        message = "The stored original could not be found on disk."
    elif actual_sha == ev.sha256 and actual_size == ev.size_bytes:
        result = IntegrityStatus.verified
        message = "The current content matches the SHA-256 recorded at upload."
    else:
        result = IntegrityStatus.mismatch
        message = MISMATCH_MESSAGE

    now = utcnow()
    ev.integrity_status = result
    ev.last_verified_at = now
    db.flush()

    append_custody(
        db, investigation_id=ev.investigation_id, evidence_id=ev.id, action="HASH_VERIFIED",
        actor_id=access.user.id,
        details={
            "evidence": ev.display_id, "result": result.value,
            "expected_sha256": ev.sha256, "actual_sha256": actual_sha,
            "expected_size": ev.size_bytes, "actual_size": actual_size,
        },
    )
    append_audit(
        db, scope=investigation_scope(ev.investigation_id), action="EVIDENCE_VERIFIED",
        actor_id=access.user.id, target_type="evidence", target_id=ev.id, ip=ctx.ip,
        user_agent=ctx.user_agent, details={"evidence": ev.display_id, "result": result.value},
    )
    db.commit()
    return VerifyResult(
        evidence=ev, result=result, expected_sha256=ev.sha256, actual_sha256=actual_sha,
        expected_size=ev.size_bytes, actual_size=actual_size, verified_at=now, message=message,
    )


def integrity_summary(db: Session, inv_id: uuid.UUID) -> dict[str, Any]:
    rows = db.execute(
        select(Evidence.integrity_status, func.count())
        .where(Evidence.investigation_id == inv_id)
        .group_by(Evidence.integrity_status)
    ).all()
    counts = {status.value: 0 for status in IntegrityStatus}
    for status, n in rows:
        counts[status.value] = n
    last = db.scalar(
        select(func.max(Evidence.last_verified_at)).where(Evidence.investigation_id == inv_id)
    )
    return {"total": sum(counts.values()), "last_verified_at": last, **counts}


# ------------------------------------------------------------------ custody
def list_custody(
    db: Session,
    inv_id: uuid.UUID,
    params: PageParams,
    *,
    evidence_id: uuid.UUID | None = None,
    action: str | None = None,
):
    if evidence_id is not None:
        _get(db, inv_id, evidence_id)  # 404 for evidence that is not in this investigation
    stmt = (
        select(ChainOfCustody, User.display_name, Evidence.evidence_no)
        .join(User, User.id == ChainOfCustody.actor_id)
        .outerjoin(Evidence, Evidence.id == ChainOfCustody.evidence_id)
        .where(ChainOfCustody.investigation_id == inv_id)
    )
    if evidence_id is not None:
        stmt = stmt.where(ChainOfCustody.evidence_id == evidence_id)
    if action:
        stmt = stmt.where(ChainOfCustody.action == action.strip().upper())
    return paginate_rows(db, stmt.order_by(ChainOfCustody.seq), params)


def verify_chain(db: Session, inv_id: uuid.UUID) -> ChainVerification:
    return verify_custody_chain(db, inv_id)