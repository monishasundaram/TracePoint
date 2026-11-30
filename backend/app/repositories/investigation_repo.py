from __future__ import annotations

import uuid

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, lazyload

from app.models import Investigation, InvestigationMember, InvestigationStatus, MemberRole
from app.utils.text import like_pattern


def get_membership(
    db: Session, investigation_id: uuid.UUID, user_id: uuid.UUID
) -> InvestigationMember | None:
    return db.get(InvestigationMember, (investigation_id, user_id))


def count_members(db: Session, investigation_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(InvestigationMember).where(
            InvestigationMember.investigation_id == investigation_id
        )
    ) or 0


def count_leads(db: Session, investigation_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(InvestigationMember).where(
            InvestigationMember.investigation_id == investigation_id,
            InvestigationMember.member_role == MemberRole.lead,
        )
    ) or 0


def list_for_user_stmt(
    user_id: uuid.UUID,
    *,
    status: InvestigationStatus | None = None,
    tag: str | None = None,
    q: str | None = None,
) -> Select:
    """Investigations the user is a member of (never anyone else's). Rows: (Investigation, member_role)."""
    stmt = (
        select(Investigation, InvestigationMember.member_role)
        .join(InvestigationMember, InvestigationMember.investigation_id == Investigation.id)
        .where(InvestigationMember.user_id == user_id, Investigation.deleted_at.is_(None))
        .options(lazyload(Investigation.members))
    )
    if status is not None:
        stmt = stmt.where(Investigation.status == status)
    if tag:
        stmt = stmt.where(Investigation.tags.contains([tag.strip().lower()]))
    if q:
        q = q.strip()
        stmt = stmt.where(
            or_(
                Investigation.search_vector.op("@@", is_comparison=True)(
                    func.plainto_tsquery("simple", q)
                ),
                Investigation.title.ilike(like_pattern(q), escape="\\"),
            )
        )
    return stmt.order_by(Investigation.updated_at.desc(), Investigation.id)