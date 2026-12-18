from datetime import datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import Date, String, cast, func, literal, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models import (
    AuditLog, Event, Evidence, Finding, Investigation, InvestigationMember, InvestigationStatus, User,
)
from app.schemas.dashboard import (
    DashboardActivityDayOut, DashboardActivityItemOut, DashboardActivityOut, DashboardSummaryOut,
)
from app.security.permissions import get_current_user

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _authorized_investigation_ids(user: User):
    return (
        select(Investigation.id)
        .join(InvestigationMember, InvestigationMember.investigation_id == Investigation.id)
        .where(
            InvestigationMember.user_id == user.id,
            Investigation.deleted_at.is_(None),
        )
    )


def _count_for_user(db: Session, model, user: User) -> int:
    return db.scalar(
        select(func.count()).select_from(model).where(
            model.investigation_id.in_(_authorized_investigation_ids(user))
        )
    ) or 0


@router.get("/summary", response_model=DashboardSummaryOut)
def summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    statuses = db.execute(
        select(Investigation.status, func.count(Investigation.id))
        .join(InvestigationMember, InvestigationMember.investigation_id == Investigation.id)
        .where(
            InvestigationMember.user_id == user.id,
            Investigation.deleted_at.is_(None),
        )
        .group_by(Investigation.status)
    ).all()
    counts = {status: count for status, count in statuses}
    total_investigations = sum(counts.values())
    return DashboardSummaryOut(
        investigations_total=total_investigations,
        investigations_open=counts.get(InvestigationStatus.open, 0),
        investigations_active=counts.get(InvestigationStatus.active, 0),
        evidence_total=_count_for_user(db, Evidence, user),
        events_total=_count_for_user(db, Event, user),
        findings_total=_count_for_user(db, Finding, user),
    )


@router.get("/activity", response_model=DashboardActivityOut)
def activity(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    membership_join = InvestigationMember.investigation_id == Investigation.id
    visible_cases = (
        InvestigationMember.user_id == user.id,
        Investigation.deleted_at.is_(None),
    )
    scope_expression = literal("inv:") + cast(Investigation.id, String)

    recent_rows = db.execute(
        select(
            AuditLog.action,
            AuditLog.occurred_at,
            Investigation.id,
            Investigation.case_number,
            Investigation.title,
        )
        .join(Investigation, AuditLog.scope == scope_expression)
        .join(InvestigationMember, membership_join)
        .where(*visible_cases)
        .order_by(AuditLog.occurred_at.desc(), AuditLog.seq.desc())
        .limit(10)
    ).all()

    today = datetime.now(timezone.utc).date()
    first_day = today - timedelta(days=13)
    start_at = datetime.combine(first_day, time.min, tzinfo=timezone.utc)
    utc_day = cast(func.timezone("UTC", AuditLog.occurred_at), Date).label("date")
    daily_rows = db.execute(
        select(utc_day, func.count(AuditLog.id))
        .join(Investigation, AuditLog.scope == scope_expression)
        .join(InvestigationMember, membership_join)
        .where(*visible_cases, AuditLog.occurred_at >= start_at)
        .group_by(utc_day)
        .order_by(utc_day)
    ).all()
    daily_counts = {day: count for day, count in daily_rows}

    return DashboardActivityOut(
        recent_activity=[
            DashboardActivityItemOut(
                action=action,
                occurred_at=occurred_at,
                investigation_id=investigation_id,
                case_number=case_number,
                investigation_title=title,
            )
            for action, occurred_at, investigation_id, case_number, title in recent_rows
        ],
        activity_by_day=[
            DashboardActivityDayOut(
                date=first_day + timedelta(days=offset),
                count=daily_counts.get(first_day + timedelta(days=offset), 0),
            )
            for offset in range(14)
        ],
    )
