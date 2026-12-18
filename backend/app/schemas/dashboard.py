from datetime import date, datetime
import uuid

from pydantic import BaseModel


class DashboardSummaryOut(BaseModel):
    investigations_total: int
    investigations_open: int
    investigations_active: int
    evidence_total: int
    events_total: int
    findings_total: int


class DashboardActivityItemOut(BaseModel):
    action: str
    occurred_at: datetime
    investigation_id: uuid.UUID
    case_number: str
    investigation_title: str


class DashboardActivityDayOut(BaseModel):
    date: date
    count: int


class DashboardActivityOut(BaseModel):
    recent_activity: list[DashboardActivityItemOut]
    activity_by_day: list[DashboardActivityDayOut]
