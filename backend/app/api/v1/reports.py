import uuid

from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import PageParams
from app.schemas.reports import ReportCreate, ReportOut, ReportPage
from app.security.permissions import InvestigationAccess, require_membership
from app.services import report_service as svc

router = APIRouter(prefix="/investigations/{investigation_id}/reports", tags=["reports"])
Member = Depends(require_membership())


def _out(report) -> ReportOut:
    return ReportOut(
        id=report.id, title=report.title, sha256=report.sha256,
        size_bytes=report.size_bytes, parameters=report.parameters,
        source_snapshot=report.source_snapshot, generated_at=report.generated_at,
    )


@router.post("", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
def create_report(
    body: ReportCreate,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return _out(svc.generate_report(db, access, body, ctx))


@router.get("", response_model=ReportPage)
def list_reports(
    params: PageParams = Depends(),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_reports(db, access.investigation.id, params)
    return ReportPage(
        items=[_out(report) for report in rows], total=total,
        page=params.page, page_size=params.page_size,
    )


@router.get("/{report_id}/download", response_model=None)
def download_report(
    report_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    path, filename = svc.prepare_download(db, access, report_id, ctx)
    return FileResponse(
        path, media_type="application/pdf", filename=filename,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
