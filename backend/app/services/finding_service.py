from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.errors import AppError, conflict, not_found
from app.core.pagination import PageParams, paginate_rows
from app.models import (
    ConfidenceLevel, Entity, Event, Evidence, EvidenceRelationship, Finding, FindingLink,
    FindingLinkType, FindingStatus, Investigation, InvestigationStatus, User,
)
from app.schemas.findings import FindingCreate, FindingLinkIn, FindingUpdate
from app.security.permissions import InvestigationAccess
from app.services.audit_service import append_audit, investigation_scope
from app.utils.hashing import sha256_hex

_TARGET_MODELS = {
    FindingLinkType.evidence: Evidence,
    FindingLinkType.event: Event,
    FindingLinkType.entity: Entity,
    FindingLinkType.relationship: EvidenceRelationship,
}
_ALLOWED_TRANSITIONS = {
    FindingStatus.draft: {FindingStatus.under_review, FindingStatus.rejected},
    FindingStatus.under_review: {FindingStatus.draft, FindingStatus.confirmed, FindingStatus.rejected},
    FindingStatus.confirmed: {FindingStatus.superseded},
    FindingStatus.rejected: {FindingStatus.draft, FindingStatus.superseded},
    FindingStatus.superseded: set(),
}


def _get_finding(db: Session, inv_id: uuid.UUID, finding_id: uuid.UUID, *, lock: bool = False) -> Finding:
    stmt = select(Finding).where(
        Finding.id == finding_id, Finding.investigation_id == inv_id
    )
    if lock:
        stmt = stmt.with_for_update()
    finding = db.scalar(stmt)
    if finding is None:
        raise not_found("Finding not found")
    return finding


def _ensure_writable(db: Session, inv_id: uuid.UUID) -> None:
    inv = db.scalar(select(Investigation).where(Investigation.id == inv_id).with_for_update())
    if inv is None or inv.deleted_at is not None:
        raise not_found("Investigation not found")
    if inv.status == InvestigationStatus.archived:
        raise conflict("Investigation is archived; unarchive it first")


def _audit(
    db: Session,
    access: InvestigationAccess,
    action: str,
    finding: Finding,
    ctx: RequestContext,
    details: dict[str, Any],
) -> None:
    append_audit(
        db, scope=investigation_scope(finding.investigation_id), action=action,
        actor_id=access.user.id, target_type="finding", target_id=finding.id,
        ip=ctx.ip, user_agent=ctx.user_agent, details=details,
    )


def create_finding(
    db: Session, access: InvestigationAccess, data: FindingCreate, ctx: RequestContext
) -> Finding:
    inv_id = access.investigation.id
    _ensure_writable(db, inv_id)
    last_no = db.scalar(select(func.max(Finding.finding_no)).where(Finding.investigation_id == inv_id)) or 0
    finding = Finding(
        investigation_id=inv_id, finding_no=last_no + 1, title=data.title,
        category=data.category, summary=data.summary, confidence=data.confidence,
        limitations=data.limitations, author_id=access.user.id,
    )
    db.add(finding)
    db.flush()
    _audit(db, access, "FINDING_CREATED", finding, ctx, {
        "finding": finding.display_id, "category": finding.category,
        "summary_sha256": sha256_hex(finding.summary.encode("utf-8")),
    })
    db.commit()
    db.refresh(finding)
    return finding


def list_findings(
    db: Session,
    inv_id: uuid.UUID,
    params: PageParams,
    *,
    status: FindingStatus | None = None,
    category: str | None = None,
    q: str | None = None,
):
    stmt = (
        select(Finding, User.display_name, func.count(FindingLink.target_id))
        .join(User, User.id == Finding.author_id)
        .outerjoin(FindingLink, FindingLink.finding_id == Finding.id)
        .where(Finding.investigation_id == inv_id)
        .group_by(Finding.id, User.display_name)
        .order_by(Finding.created_at.desc(), Finding.finding_no.desc())
    )
    if status is not None:
        stmt = stmt.where(Finding.status == status)
    if category:
        stmt = stmt.where(Finding.category == category.strip())
    if q and q.strip():
        stmt = stmt.where(Finding.search_vector.op("@@", is_comparison=True)(func.plainto_tsquery("simple", q.strip())))
    return paginate_rows(db, stmt, params)


def _target_label(db: Session, inv_id: uuid.UUID, link: FindingLink) -> str:
    model = _TARGET_MODELS[link.link_type]
    target = db.scalar(
        select(model).where(model.id == link.target_id, model.investigation_id == inv_id)
    )
    if target is None:
        raise not_found("A linked source was not found in this investigation")
    if link.link_type in (FindingLinkType.evidence, FindingLinkType.event):
        return target.display_id
    if link.link_type == FindingLinkType.entity:
        return f"{target.entity_type.value}: {target.label}"
    return (
        f"{target.src_type.value} {target.relation_type.value} {target.dst_type.value} "
        f"({target.basis.value}; {target.status.value})"
    )


def get_finding_detail(db: Session, inv_id: uuid.UUID, finding_id: uuid.UUID):
    finding = _get_finding(db, inv_id, finding_id)
    author_name = db.scalar(select(User.display_name).where(User.id == finding.author_id))
    link_rows = list(db.scalars(
        select(FindingLink).where(FindingLink.finding_id == finding.id)
        .order_by(FindingLink.link_type, FindingLink.target_id)
    ))
    links = [
        {
            "link_type": link.link_type,
            "target_id": link.target_id,
            "target_label": _target_label(db, inv_id, link),
            "observation": link.observation,
        }
        for link in link_rows
    ]
    return finding, author_name, links


def update_finding(
    db: Session, access: InvestigationAccess, finding_id: uuid.UUID,
    data: FindingUpdate, ctx: RequestContext,
) -> Finding:
    inv_id = access.investigation.id
    _ensure_writable(db, inv_id)
    finding = _get_finding(db, inv_id, finding_id, lock=True)
    changes: dict[str, Any] = {}
    for field, value in data.model_dump(exclude_unset=True).items():
        if value is None and field != "category":
            continue
        if field == "confidence" and value == ConfidenceLevel.undetermined and finding.status in {
            FindingStatus.under_review, FindingStatus.confirmed,
        }:
            raise conflict("Findings under review or confirmed must retain a determined confidence level")
        old = getattr(finding, field)
        if old != value:
            changes[field] = {
                "from_sha256": sha256_hex(str(old).encode("utf-8")) if old is not None else None,
                "to_sha256": sha256_hex(str(value).encode("utf-8")) if value is not None else None,
            }
            setattr(finding, field, value)
    if not changes:
        return finding
    db.flush()
    _audit(db, access, "FINDING_UPDATED", finding, ctx, {"changes": changes})
    db.commit()
    db.refresh(finding)
    return finding


def replace_links(
    db: Session, access: InvestigationAccess, finding_id: uuid.UUID,
    inputs: list[FindingLinkIn], ctx: RequestContext,
) -> Finding:
    inv_id = access.investigation.id
    _ensure_writable(db, inv_id)
    finding = _get_finding(db, inv_id, finding_id, lock=True)
    keys = [(item.link_type, item.target_id) for item in inputs]
    if len(keys) != len(set(keys)):
        raise AppError("VALIDATION_ERROR", "Each finding source can be linked only once", 422)
    if finding.status == FindingStatus.confirmed and not inputs:
        raise conflict("A confirmed finding must keep at least one provenance link")
    for item in inputs:
        model = _TARGET_MODELS[item.link_type]
        exists = db.scalar(select(model.id).where(
            model.id == item.target_id, model.investigation_id == inv_id
        ))
        if exists is None:
            raise not_found("A linked source was not found in this investigation")

    previous_count = db.scalar(select(func.count()).select_from(FindingLink).where(FindingLink.finding_id == finding.id)) or 0
    db.execute(delete(FindingLink).where(FindingLink.finding_id == finding.id))
    db.add_all([
        FindingLink(finding_id=finding.id, link_type=item.link_type,
                    target_id=item.target_id, observation=item.observation)
        for item in inputs
    ])
    db.flush()
    _audit(db, access, "FINDING_LINKS_REPLACED", finding, ctx, {
        "previous_count": previous_count,
        "link_count": len(inputs),
        "link_types": sorted({item.link_type.value for item in inputs}),
    })
    db.commit()
    db.refresh(finding)
    return finding


def change_status(
    db: Session, access: InvestigationAccess, finding_id: uuid.UUID,
    target: FindingStatus, ctx: RequestContext,
) -> Finding:
    inv_id = access.investigation.id
    _ensure_writable(db, inv_id)
    finding = _get_finding(db, inv_id, finding_id, lock=True)
    if target == finding.status:
        return finding
    if target not in _ALLOWED_TRANSITIONS[finding.status]:
        raise conflict(f"Transition from {finding.status.value} to {target.value} is not allowed")
    if target in (FindingStatus.under_review, FindingStatus.confirmed) and finding.confidence == ConfidenceLevel.undetermined:
        raise conflict("Set confidence before moving a finding under review or confirming it")
    if target == FindingStatus.confirmed:
        count = db.scalar(select(func.count()).select_from(FindingLink).where(FindingLink.finding_id == finding.id)) or 0
        if count < 1:
            raise conflict("A finding needs at least one provenance link before it can be confirmed")
    previous = finding.status
    finding.status = target
    db.flush()
    _audit(db, access, "FINDING_STATUS_CHANGED", finding, ctx, {
        "from": previous.value, "to": target.value,
        "confidence": finding.confidence.value,
    })
    db.commit()
    db.refresh(finding)
    return finding
