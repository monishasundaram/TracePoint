from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session, lazyload

from app.core.context import RequestContext
from app.core.errors import AppError, conflict, forbidden, not_found
from app.core.pagination import PageParams, paginate_rows
from app.models import (
    AuditLog, Investigation, InvestigationMember, InvestigationNote, InvestigationStatus,
    MemberRole, User,
)
from app.repositories import investigation_repo
from app.schemas.investigation import InvestigationCreate, InvestigationUpdate
from app.security.hashchain import ChainVerification
from app.security.permissions import InvestigationAccess
from app.services import audit_service
from app.services.audit_service import append_audit, investigation_scope
from app.utils.hashing import sha256_hex
from app.utils.time import utcnow


def _audit(
    db: Session, inv_id: uuid.UUID, action: str, user: User, ctx: RequestContext,
    target_type: str | None = None, target_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    append_audit(
        db, scope=investigation_scope(inv_id), action=action, actor_id=user.id,
        target_type=target_type, target_id=target_id, ip=ctx.ip, user_agent=ctx.user_agent,
        details=details,
    )


def _lock(db: Session, inv_id: uuid.UUID) -> Investigation:
    """Row-lock the investigation to serialise lead/member/status changes."""
    return db.execute(
        select(Investigation)
        .where(Investigation.id == inv_id)
        .options(lazyload(Investigation.members))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def _ensure_mutable(inv: Investigation) -> None:
    if inv.deleted_at is not None:
        raise not_found("Investigation not found")
    if inv.status == InvestigationStatus.archived:
        raise conflict("Investigation is archived; unarchive it first")


# ---------------------------------------------------------------- investigations
def create_investigation(
    db: Session, user: User, data: InvestigationCreate, ctx: RequestContext
) -> Investigation:
    inv = Investigation(
        title=data.title, description=data.description, tags=data.tags, created_by=user.id
    )
    db.add(inv)
    db.flush()
    db.add(
        InvestigationMember(
            investigation_id=inv.id, user_id=user.id, member_role=MemberRole.lead, added_by=user.id
        )
    )
    db.flush()
    db.refresh(inv)  # loads server-generated case_number / timestamps
    _audit(
        db, inv.id, "INVESTIGATION_CREATED", user, ctx, "investigation", inv.id,
        {"case_number": inv.case_number, "title": inv.title, "tags": list(inv.tags)},
    )
    db.commit()
    return inv


def list_investigations(
    db: Session, user: User, params: PageParams, *,
    status: InvestigationStatus | None, tag: str | None, q: str | None,
) -> tuple[list[tuple[Investigation, MemberRole]], int]:
    stmt = investigation_repo.list_for_user_stmt(user.id, status=status, tag=tag, q=q)
    rows, total = paginate_rows(db, stmt, params)
    return [(r[0], r[1]) for r in rows], total


def update_investigation(
    db: Session, access: InvestigationAccess, data: InvestigationUpdate, ctx: RequestContext
) -> Investigation:
    inv = _lock(db, access.investigation.id)
    _ensure_mutable(inv)
    if data.status == InvestigationStatus.archived:
        raise AppError("VALIDATION_ERROR", "Use the archive endpoint to archive an investigation", 422)

    changes: dict[str, Any] = {}
    if data.title is not None and data.title != inv.title:
        changes["title"] = {"from": inv.title, "to": data.title}
        inv.title = data.title
    if data.description is not None and data.description != inv.description:
        changes["description"] = {
            "from_sha256": sha256_hex(inv.description.encode()),
            "to_sha256": sha256_hex(data.description.encode()),
        }
        inv.description = data.description
    if data.tags is not None and data.tags != list(inv.tags):
        changes["tags"] = {"from": list(inv.tags), "to": data.tags}
        inv.tags = data.tags
    if data.status is not None and data.status != inv.status:
        changes["status"] = {"from": inv.status.value, "to": data.status.value}
        inv.status = data.status

    if not changes:
        return inv
    db.flush()
    _audit(db, inv.id, "INVESTIGATION_UPDATED", access.user, ctx, "investigation", inv.id,
           {"changes": changes})
    db.commit()
    db.refresh(inv)
    return inv


def archive_investigation(db: Session, access: InvestigationAccess, ctx: RequestContext) -> Investigation:
    inv = _lock(db, access.investigation.id)
    if inv.status == InvestigationStatus.archived:
        raise conflict("Investigation is already archived")
    previous = inv.status.value
    inv.status = InvestigationStatus.archived
    inv.archived_at = utcnow()
    db.flush()
    _audit(db, inv.id, "INVESTIGATION_ARCHIVED", access.user, ctx, "investigation", inv.id,
           {"previous_status": previous})
    db.commit()
    db.refresh(inv)
    return inv


def unarchive_investigation(db: Session, access: InvestigationAccess, ctx: RequestContext) -> Investigation:
    inv = _lock(db, access.investigation.id)
    if inv.status != InvestigationStatus.archived:
        raise conflict("Investigation is not archived")
    inv.status = InvestigationStatus.closed  # restored as 'closed'; the lead can reopen via PATCH
    inv.archived_at = None
    db.flush()
    _audit(db, inv.id, "INVESTIGATION_UNARCHIVED", access.user, ctx, "investigation", inv.id,
           {"restored_status": "closed"})
    db.commit()
    db.refresh(inv)
    return inv


def delete_investigation(db: Session, access: InvestigationAccess, ctx: RequestContext) -> None:
    """Soft delete only. Audit/custody history is retained (ARCHITECTURE D11)."""
    inv = _lock(db, access.investigation.id)
    if inv.status not in (InvestigationStatus.closed, InvestigationStatus.archived):
        raise conflict("Only closed or archived investigations can be deleted")
    inv.deleted_at = utcnow()
    db.flush()
    _audit(db, inv.id, "INVESTIGATION_DELETED", access.user, ctx, "investigation", inv.id,
           {"case_number": inv.case_number, "status": inv.status.value})
    db.commit()


# ---------------------------------------------------------------------- members
def list_members(db: Session, inv_id: uuid.UUID) -> list[InvestigationMember]:
    stmt = (
        select(InvestigationMember)
        .where(InvestigationMember.investigation_id == inv_id)
        .order_by(InvestigationMember.added_at, InvestigationMember.user_id)
    )
    return list(db.scalars(stmt).all())


def add_member(
    db: Session, access: InvestigationAccess, user_id: uuid.UUID, role: MemberRole, ctx: RequestContext
) -> InvestigationMember:
    inv = _lock(db, access.investigation.id)
    _ensure_mutable(inv)
    target = db.get(User, user_id)
    if target is None or not target.is_active:
        raise not_found("User not found")
    if investigation_repo.get_membership(db, inv.id, user_id) is not None:
        raise conflict("User is already a member of this investigation")
    member = InvestigationMember(
        investigation_id=inv.id, user_id=user_id, member_role=role, added_by=access.user.id
    )
    db.add(member)
    db.flush()
    db.refresh(member)
    _audit(db, inv.id, "MEMBER_ADDED", access.user, ctx, "user", user_id,
           {"member_role": role.value})
    db.commit()
    return member


def update_member_role(
    db: Session, access: InvestigationAccess, user_id: uuid.UUID, role: MemberRole, ctx: RequestContext
) -> InvestigationMember:
    inv = _lock(db, access.investigation.id)
    _ensure_mutable(inv)
    member = investigation_repo.get_membership(db, inv.id, user_id)
    if member is None:
        raise not_found("Member not found")
    if member.member_role == role:
        return member
    if member.member_role == MemberRole.lead and investigation_repo.count_leads(db, inv.id) <= 1:
        raise conflict("An investigation must keep at least one lead")
    previous = member.member_role.value
    member.member_role = role
    db.flush()
    _audit(db, inv.id, "MEMBER_ROLE_CHANGED", access.user, ctx, "user", user_id,
           {"from": previous, "to": role.value})
    db.commit()
    db.refresh(member)
    return member


def remove_member(
    db: Session, access: InvestigationAccess, user_id: uuid.UUID, ctx: RequestContext
) -> None:
    inv = _lock(db, access.investigation.id)
    _ensure_mutable(inv)
    member = investigation_repo.get_membership(db, inv.id, user_id)
    if member is None:
        raise not_found("Member not found")
    if member.member_role == MemberRole.lead and investigation_repo.count_leads(db, inv.id) <= 1:
        raise conflict("Cannot remove the last lead of an investigation")
    role = member.member_role.value
    db.delete(member)
    db.flush()
    _audit(db, inv.id, "MEMBER_REMOVED", access.user, ctx, "user", user_id, {"member_role": role})
    db.commit()


# ------------------------------------------------------------------------ notes
def list_notes(db: Session, inv_id: uuid.UUID, params: PageParams):
    stmt = (
        select(InvestigationNote, User.display_name)
        .join(User, User.id == InvestigationNote.author_id)
        .where(InvestigationNote.investigation_id == inv_id)
        .order_by(InvestigationNote.pinned.desc(), InvestigationNote.created_at.desc(),
                  InvestigationNote.id)
    )
    return paginate_rows(db, stmt, params)


def _get_note(db: Session, inv_id: uuid.UUID, note_id: uuid.UUID) -> InvestigationNote:
    note = db.scalar(
        select(InvestigationNote).where(
            InvestigationNote.id == note_id, InvestigationNote.investigation_id == inv_id
        )
    )
    if note is None:
        raise not_found("Note not found")
    return note


def create_note(
    db: Session, access: InvestigationAccess, body: str, pinned: bool, ctx: RequestContext
) -> InvestigationNote:
    _ensure_mutable(access.investigation)
    note = InvestigationNote(
        investigation_id=access.investigation.id, author_id=access.user.id, body=body, pinned=pinned
    )
    db.add(note)
    db.flush()
    db.refresh(note)
    _audit(db, note.investigation_id, "NOTE_CREATED", access.user, ctx, "note", note.id,
           {"body_sha256": sha256_hex(body.encode()), "pinned": pinned})
    db.commit()
    return note


def _check_note_rights(access: InvestigationAccess, note: InvestigationNote) -> None:
    if note.author_id != access.user.id and access.member_role != MemberRole.lead:
        raise forbidden("Only the note's author or an investigation lead can do this")


def update_note(
    db: Session, access: InvestigationAccess, note_id: uuid.UUID,
    body: str | None, pinned: bool | None, ctx: RequestContext,
) -> InvestigationNote:
    _ensure_mutable(access.investigation)
    note = _get_note(db, access.investigation.id, note_id)
    _check_note_rights(access, note)
    details: dict[str, Any] = {}
    if body is not None and body != note.body:
        details["body_from_sha256"] = sha256_hex(note.body.encode())
        details["body_to_sha256"] = sha256_hex(body.encode())
        note.body = body
    if pinned is not None and pinned != note.pinned:
        details["pinned"] = {"from": note.pinned, "to": pinned}
        note.pinned = pinned
    if not details:
        return note
    db.flush()
    _audit(db, note.investigation_id, "NOTE_UPDATED", access.user, ctx, "note", note.id, details)
    db.commit()
    db.refresh(note)
    return note


def delete_note(
    db: Session, access: InvestigationAccess, note_id: uuid.UUID, ctx: RequestContext
) -> None:
    _ensure_mutable(access.investigation)
    note = _get_note(db, access.investigation.id, note_id)
    _check_note_rights(access, note)
    digest = sha256_hex(note.body.encode())
    db.execute(delete(InvestigationNote).where(InvestigationNote.id == note.id))
    db.expire_all()
    _audit(db, access.investigation.id, "NOTE_DELETED", access.user, ctx, "note", note_id,
           {"body_sha256": digest})
    db.commit()


# ---------------------------------------------------------------------- history
def list_history(db: Session, inv_id: uuid.UUID, params: PageParams):
    stmt = (
        select(AuditLog, User.display_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.scope == investigation_scope(inv_id))
        .order_by(desc(AuditLog.seq))
    )
    return paginate_rows(db, stmt, params)


def verify_audit_chain(db: Session, inv_id: uuid.UUID) -> ChainVerification:
    return audit_service.verify_scope(db, investigation_scope(inv_id))