import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import Page, PageParams
from app.models import JobKind, JobStatus, MemberRole
from app.schemas.analysis import (
    AnalyzeResponse, ChunkOut, ColumnsResponse, EventMapping, JobOut, MappingOut,
    MetadataItemOut, MetadataResponse, VerifyAllResponse,
)
from app.security.permissions import InvestigationAccess, require_membership
from app.services import analysis_service as svc

router = APIRouter(prefix="/investigations/{investigation_id}", tags=["analysis"])

Member = Depends(require_membership())
Lead = Depends(require_membership(MemberRole.lead))


@router.post("/evidence/verify-all", response_model=VerifyAllResponse)
def verify_all(
    access: InvestigationAccess = Lead,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    """Queue an integrity re-verification (re-hash against the upload-time SHA-256) of every item."""
    return VerifyAllResponse(queued=svc.verify_all(db, access, ctx))


@router.post("/evidence/{evidence_id}/analyze", response_model=AnalyzeResponse, status_code=202)
def analyze(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    job, ev = svc.queue_analysis(db, access, evidence_id, ctx)
    return AnalyzeResponse(job=JobOut.from_row(job, ev.evidence_no))


@router.get("/evidence/{evidence_id}/jobs", response_model=Page[JobOut])
def evidence_jobs(
    evidence_id: uuid.UUID,
    params: PageParams = Depends(),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_jobs(db, access.investigation.id, params, evidence_id=evidence_id)
    return Page[JobOut](
        items=[JobOut.from_row(j, no) for j, no in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.get("/jobs", response_model=Page[JobOut])
def investigation_jobs(
    params: PageParams = Depends(),
    status_filter: JobStatus | None = Query(None, alias="status"),
    kind: JobKind | None = None,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_jobs(db, access.investigation.id, params, status=status_filter, kind=kind)
    return Page[JobOut](
        items=[JobOut.from_row(j, no) for j, no in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.get("/evidence/{evidence_id}/metadata", response_model=MetadataResponse)
def evidence_metadata(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    ev, job, rows = svc.get_metadata(db, access.investigation.id, evidence_id)
    groups: dict[str, list[MetadataItemOut]] = {}
    for row in rows:
        groups.setdefault(row.namespace, []).append(
            MetadataItemOut(key=row.key, presence=row.presence, value=row.value)
        )
    return MetadataResponse(
        evidence_id=ev.id, display_id=ev.display_id,
        job_id=job.id if job else None,
        processor=f"{job.processor_name}@{job.processor_version}" if job else None,
        analysed_at=job.finished_at if job else None, groups=groups,
    )


@router.get("/evidence/{evidence_id}/content", response_model=Page[ChunkOut])
def evidence_content(
    evidence_id: uuid.UUID,
    params: PageParams = Depends(),
    q: str | None = Query(None, max_length=200),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    """Extracted text in locator-tagged chunks; `q` searches within this item."""
    chunks, total = svc.list_chunks(db, access.investigation.id, evidence_id, params, q)
    return Page[ChunkOut](
        items=[ChunkOut(chunk_index=c.chunk_index, locator=c.locator, content=c.content) for c in chunks],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.get("/evidence/{evidence_id}/columns", response_model=ColumnsResponse)
def evidence_columns(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    return ColumnsResponse(**svc.get_columns(db, access.investigation.id, evidence_id))


@router.put("/evidence/{evidence_id}/mapping", response_model=MappingOut)
def set_mapping(
    evidence_id: uuid.UUID,
    body: EventMapping,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    mapping, notes = svc.set_mapping(db, access, evidence_id, body, ctx)
    return MappingOut(evidence_id=evidence_id, mapping=EventMapping(**mapping), notes=notes)


@router.get("/evidence/{evidence_id}/preview", response_model=None)
def evidence_preview(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    """Re-encoded thumbnail for images (never the original bytes; metadata is stripped)."""
    path = svc.get_preview_path(db, access.investigation.id, evidence_id)
    return FileResponse(path, media_type="image/jpeg")