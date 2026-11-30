import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import Page, PageParams
from app.models import InvestigationStatus, MemberRole, User
from app.repositories import investigation_repo
from app.schemas.investigation import (
    AuditEntryOut, ChainVerificationOut, InvestigationCreate, InvestigationDetail,
    InvestigationOut, InvestigationUpdate, MemberAdd, MemberOut, MemberRoleUpdate, NoteCreate,
    NoteOut, NoteUpdate,
)
from app.security.permissions import InvestigationAccess, get_current_user, require_membership
from app.services import investigation_service as svc

router = APIRouter(prefix="/investigations", tags=["investigations"])

Member = Depends(require_membership())
Lead = Depends(require_membership(MemberRole.lead))


def _detail(db: Session, access: InvestigationAccess) -> InvestigationDetail:
    out = InvestigationOut.from_model(access.investigation, access.member_role)
    return InvestigationDetail(
        **out.model_dump(), member_count=investigation_repo.count_members(db, access.investigation.id)
    )


def _note_out(note, author_name: str) -> NoteOut:
    return NoteOut(
        id=note.id, investigation_id=note.investigation_id, author_id=note.author_id,
        author_name=author_name, body=note.body, pinned=note.pinned,
        created_at=note.created_at, updated_at=note.updated_at,
    )


# ------------------------------------------------------------ investigations
@router.get("", response_model=Page[InvestigationOut])
def list_investigations(
    params: PageParams = Depends(),
    status_filter: InvestigationStatus | None = Query(None, alias="status"),
    tag: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows, total = svc.list_investigations(db, user, params, status=status_filter, tag=tag, q=q)
    return Page[InvestigationOut](
        items=[InvestigationOut.from_model(inv, role) for inv, role in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.post("", response_model=InvestigationOut, status_code=201)
def create_investigation(
    body: InvestigationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    inv = svc.create_investigation(db, user, body, ctx)
    return InvestigationOut.from_model(inv, MemberRole.lead)


@router.get("/{investigation_id}", response_model=InvestigationDetail)
def get_investigation(
    access: InvestigationAccess = Member, db: Session = Depends(get_db)
):
    return _detail(db, access)


@router.patch("/{investigation_id}", response_model=InvestigationOut)
def update_investigation(
    body: InvestigationUpdate,
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    inv = svc.update_investigation(db, access, body, ctx)
    return InvestigationOut.from_model(inv, access.member_role)


@router.post("/{investigation_id}/archive", response_model=InvestigationOut)
def archive_investigation(
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return InvestigationOut.from_model(svc.archive_investigation(db, access, ctx), access.member_role)


@router.post("/{investigation_id}/unarchive", response_model=InvestigationOut)
def unarchive_investigation(
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return InvestigationOut.from_model(svc.unarchive_investigation(db, access, ctx), access.member_role)


@router.delete("/{investigation_id}", status_code=204)
def delete_investigation(
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    svc.delete_investigation(db, access, ctx)
    return Response(status_code=204)


# ------------------------------------------------------------------- members
@router.get("/{investigation_id}/members", response_model=list[MemberOut])
def list_members(access: InvestigationAccess = Member, db: Session = Depends(get_db)):
    return [MemberOut.from_member(m) for m in svc.list_members(db, access.investigation.id)]


@router.post("/{investigation_id}/members", response_model=MemberOut, status_code=201)
def add_member(
    body: MemberAdd,
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return MemberOut.from_member(svc.add_member(db, access, body.user_id, body.member_role, ctx))


@router.patch("/{investigation_id}/members/{user_id}", response_model=MemberOut)
def update_member_role(
    user_id: uuid.UUID,
    body: MemberRoleUpdate,
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return MemberOut.from_member(svc.update_member_role(db, access, user_id, body.member_role, ctx))


@router.delete("/{investigation_id}/members/{user_id}", status_code=204)
def remove_member(
    user_id: uuid.UUID,
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    svc.remove_member(db, access, user_id, ctx)
    return Response(status_code=204)


# ------------------------------------------------------------ history / audit
@router.get("/{investigation_id}/history", response_model=Page[AuditEntryOut])
def history(
    params: PageParams = Depends(),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_history(db, access.investigation.id, params)
    return Page[AuditEntryOut](
        items=[AuditEntryOut.from_row(e, name) for e, name in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.post("/{investigation_id}/audit/verify", response_model=ChainVerificationOut)
def verify_audit(access: InvestigationAccess = Member, db: Session = Depends(get_db)):
    r = svc.verify_audit_chain(db, access.investigation.id)
    return ChainVerificationOut(
        valid=r.valid, entries_checked=r.entries_checked, head_hash=r.head_hash,
        first_invalid_seq=r.first_invalid_seq, reason=r.reason,
    )


# --------------------------------------------------------------------- notes
@router.get("/{investigation_id}/notes", response_model=Page[NoteOut])
def list_notes(
    params: PageParams = Depends(),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_notes(db, access.investigation.id, params)
    return Page[NoteOut](
        items=[_note_out(n, name) for n, name in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.post("/{investigation_id}/notes", response_model=NoteOut, status_code=201)
def create_note(
    body: NoteCreate,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    note = svc.create_note(db, access, body.body, body.pinned, ctx)
    return _note_out(note, access.user.display_name)


@router.patch("/{investigation_id}/notes/{note_id}", response_model=NoteOut)
def update_note(
    note_id: uuid.UUID,
    body: NoteUpdate,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    note = svc.update_note(db, access, note_id, body.body, body.pinned, ctx)
    author = db.get(User, note.author_id)
    return _note_out(note, author.display_name if author else "")


@router.delete("/{investigation_id}/notes/{note_id}", status_code=204)
def delete_note(
    note_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    svc.delete_note(db, access, note_id, ctx)
    return Response(status_code=204)