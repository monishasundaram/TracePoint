import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import PageParams
from app.models.event import EventOrigin, TimestampStatus
from app.schemas.analysis import JobOut
from app.schemas.timeline import (
    AnnotationIn, AnnotationOut, AnomaliesOut, AnomalyOut, CompareOut, CompareSourceOut,
    EventDetailOut, EventOut, EventPage, ExtractOut, ManualEventIn, ManualEventUpdate,
)
from app.security.permissions import InvestigationAccess, require_membership
from app.services import timeline_service as svc
from app.services.timeline_service import EventFilters
from app.timeline_engine.anomalies import HEURISTIC_NOTICE

router = APIRouter(prefix="/investigations/{investigation_id}", tags=["timeline"])

Member = Depends(require_membership())


def _as_utc(value: datetime | None) -> datetime | None:
    """A query value without an offset is read as UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def event_filters(
    time_from: datetime | None = Query(None, alias="from", description="UTC; a value without an offset is read as UTC"),
    time_to: datetime | None = Query(None, alias="to"),
    evidence_id: list[uuid.UUID] = Query(default=[]),
    origin: list[EventOrigin] = Query(default=[]),
    timestamp_status: list[TimestampStatus] = Query(default=[]),
    category: str | None = Query(None, max_length=60),
    q: str | None = Query(None, max_length=200),
    group_key: str | None = Query(None, max_length=100),
) -> EventFilters:
    return EventFilters(
        time_from=_as_utc(time_from), time_to=_as_utc(time_to), evidence_ids=evidence_id,
        origins=origin, statuses=timestamp_status, category=category, q=q, group_key=group_key,
    )


# ------------------------------------------------------------------ extraction
@router.post("/evidence/{evidence_id}/events/extract", response_model=ExtractOut)
def extract_events(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    """Extract timeline events using the saved timestamp mapping. Re-running updates the same
    events in place (identity = position in the file), so annotations and links survive."""
    out = svc.extract_for_evidence(db, access, evidence_id, ctx)
    return ExtractOut(
        job=JobOut.from_row(out.job, out.evidence.evidence_no), created=out.created, updated=out.updated,
        removed=out.removed, status_counts=out.status_counts, warnings=out.warnings, truncated=out.truncated,
    )


# ----------------------------------------------------------------------- events
@router.get("/events", response_model=EventPage)
def list_events(
    params: PageParams = Depends(),
    filters: EventFilters = Depends(event_filters),
    include_undated: bool = False,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    """Dated events in chronological order. With include_undated=true the response also carries
    the events whose timestamp is missing, ambiguous or invalid (they cannot be placed on the timeline)."""
    out = svc.list_events(db, access.investigation.id, params, filters, include_undated)
    return EventPage(
        items=[EventOut.from_row(e, no) for e, no in out["rows"]], total=out["total"],
        page=params.page, page_size=params.page_size, undated_total=out["undated_total"],
        undated=[EventOut.from_row(e, no) for e, no in out["undated"]] if out["undated"] is not None else None,
    )


@router.post("/events", response_model=EventOut, status_code=201)
def create_event(
    body: ManualEventIn,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    event, evidence_no = svc.create_manual_event(db, access, body, ctx)
    return EventOut.from_row(event, evidence_no)


@router.get("/events/{event_id}", response_model=EventDetailOut)
def get_event(
    event_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    event, evidence_no, filename, annotations = svc.get_event_detail(db, access.investigation.id, event_id)
    base = EventOut.from_row(event, evidence_no)
    return EventDetailOut(
        **base.model_dump(), source_locator=event.source_locator, raw_record=event.raw_record,
        inferred_from=event.inferred_from, evidence_filename=filename,
        annotations=[AnnotationOut.from_row(a, name) for a, name in annotations],
    )


@router.patch("/events/{event_id}", response_model=EventOut)
def update_event(
    event_id: uuid.UUID,
    body: ManualEventUpdate,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    event, evidence_no = svc.update_manual_event(db, access, event_id, body, ctx)
    return EventOut.from_row(event, evidence_no)


@router.delete("/events/{event_id}", status_code=204)
def delete_event(
    event_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    svc.delete_manual_event(db, access, event_id, ctx)
    return Response(status_code=204)


@router.post("/events/{event_id}/annotations", response_model=AnnotationOut, status_code=201)
def annotate_event(
    event_id: uuid.UUID,
    body: AnnotationIn,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    note = svc.add_annotation(db, access, event_id, body.body, ctx)
    return AnnotationOut.from_row(note, access.user.display_name)


# --------------------------------------------------------- compare / anomalies
@router.get("/timeline/compare", response_model=CompareOut)
def compare_sources(
    evidence_id: list[uuid.UUID] = Query(default=[], description="repeat for each source (2-6)"),
    limit: int = Query(500, ge=1, le=2000),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    """Align the events of several evidence items: per-source ranges, the overlapping window and the
    interleaved events inside it."""
    out = svc.compare(db, access.investigation.id, evidence_id, merged_limit=limit)
    result, evidence = out["result"], out["evidence"]
    return CompareOut(
        sources=[
            CompareSourceOut(
                evidence_id=uuid.UUID(s.evidence_id), evidence_display_id=evidence[uuid.UUID(s.evidence_id)].display_id,
                filename=evidence[uuid.UUID(s.evidence_id)].original_filename, total=s.total, dated=s.dated,
                undated=s.undated, first=s.first, last=s.last, assumed_tz_events=s.assumed_tz,
            )
            for s in result.sources
        ],
        overlap_start=result.overlap_start, overlap_end=result.overlap_end,
        events_in_overlap=result.events_in_overlap,
        merged=[EventOut.from_row(e, no) for e, no in out["merged"]],
        merged_truncated=result.merged_truncated, notes=result.notes,
    )


@router.get("/timeline/anomalies", response_model=AnomaliesOut)
def timeline_anomalies(
    evidence_id: uuid.UUID | None = None,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    """Rule-based checks (out-of-order records, gaps, bursts, unusable or assumed timestamps, future
    dates, metadata date conflicts). Heuristics with visible parameters; not proof of anything."""
    out = svc.anomalies(db, access, evidence_id)
    display, labels = out["display"], out["labels"]
    return AnomaliesOut(
        checked_at=out["checked_at"], notice=HEURISTIC_NOTICE, parameters=out["parameters"],
        events_examined=out["examined"], truncated=out["truncated"],
        anomalies=[
            AnomalyOut(
                rule_id=a.rule_id, title=a.title, severity=a.severity, description=a.description,
                evidence_id=uuid.UUID(a.evidence_id) if a.evidence_id else None,
                evidence_display_id=labels.get(a.evidence_id) if a.evidence_id else None,
                event_ids=[uuid.UUID(i) for i in a.event_ids],
                event_display_ids=[display.get(i, "") for i in a.event_ids],
                details=a.details, notice=a.notice,
            )
            for a in out["anomalies"]
        ],
    )


# ----------------------------------------------------------------------- export
@router.get("/timeline/export", response_model=None)
def export_timeline(
    format: str = Query("csv", pattern="^(csv|json)$"),
    filters: EventFilters = Depends(event_filters),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    """Download the matching events (all statuses unless filtered) as CSV or JSON with provenance
    columns. Each exported evidence item gets an EXPORTED custody entry."""
    content, media_type, filename = svc.export_events(db, access, format, filters, ctx)
    return Response(
        content=content, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
