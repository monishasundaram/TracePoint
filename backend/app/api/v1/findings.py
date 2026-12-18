import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import PageParams
from app.models import FindingStatus
from app.schemas.findings import (
    FindingCreate, FindingListItem, FindingListPage, FindingLinksReplace,
    FindingOut, FindingPage, FindingStatusChange, FindingUpdate,
)
from app.security.permissions import InvestigationAccess, require_membership
from app.services import finding_service as svc

router = APIRouter(prefix="/investigations/{investigation_id}/findings", tags=["findings"])
Member = Depends(require_membership())


def _detail(db: Session, inv_id: uuid.UUID, finding_id: uuid.UUID) -> FindingOut:
    finding, author, links = svc.get_finding_detail(db, inv_id, finding_id)
    return FindingOut.from_row(finding, author_name=author, links=links)


@router.get("", response_model=FindingListPage)
def list_findings(
    params: PageParams = Depends(),
    status_filter: FindingStatus | None = Query(None, alias="status"),
    category: str | None = Query(None, max_length=100),
    q: str | None = Query(None, max_length=200),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_findings(
        db, access.investigation.id, params, status=status_filter, category=category, q=q
    )
    return FindingListPage(
        items=[FindingListItem.from_row(f, author, count) for f, author, count in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.post("", response_model=FindingOut, status_code=status.HTTP_201_CREATED)
def create_finding(
    body: FindingCreate,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    finding = svc.create_finding(db, access, body, ctx)
    return _detail(db, access.investigation.id, finding.id)


@router.get("/{finding_id}", response_model=FindingOut)
def get_finding(
    finding_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    return _detail(db, access.investigation.id, finding_id)


@router.patch("/{finding_id}", response_model=FindingOut)
def update_finding(
    finding_id: uuid.UUID,
    body: FindingUpdate,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    svc.update_finding(db, access, finding_id, body, ctx)
    return _detail(db, access.investigation.id, finding_id)


@router.put("/{finding_id}/links", response_model=FindingOut)
def replace_links(
    finding_id: uuid.UUID,
    body: FindingLinksReplace,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    svc.replace_links(db, access, finding_id, body.links, ctx)
    return _detail(db, access.investigation.id, finding_id)


@router.post("/{finding_id}/status", response_model=FindingOut)
def change_status(
    finding_id: uuid.UUID,
    body: FindingStatusChange,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    svc.change_status(db, access, finding_id, body.status, ctx)
    return _detail(db, access.investigation.id, finding_id)
