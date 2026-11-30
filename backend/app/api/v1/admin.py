from fastapi import APIRouter, Depends
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.pagination import Page, PageParams, paginate_rows
from app.models import AuditLog, User
from app.schemas.investigation import AdminAuditEntryOut, ChainVerificationOut
from app.security.permissions import require_admin
from app.services import audit_service

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/audit", response_model=Page[AdminAuditEntryOut])
def system_audit(
    params: PageParams = Depends(),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = (
        select(AuditLog, User.display_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.scope == audit_service.SYSTEM_SCOPE)
        .order_by(desc(AuditLog.seq))
    )
    rows, total = paginate_rows(db, stmt, params)
    return Page[AdminAuditEntryOut](
        items=[AdminAuditEntryOut.from_row(e, name) for e, name in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.post("/audit/verify", response_model=ChainVerificationOut)
def verify_system_audit(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    r = audit_service.verify_scope(db, audit_service.SYSTEM_SCOPE)
    return ChainVerificationOut(
        valid=r.valid, entries_checked=r.entries_checked, head_hash=r.head_hash,
        first_invalid_seq=r.first_invalid_seq, reason=r.reason,
    )