import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import Page, PageParams
from app.core.ratelimit import limiter
from app.models import EvidenceCategory, EvidenceStatus, EvidenceType, IntegrityStatus
from app.schemas.evidence import (
    CustodyEntryOut, EvidenceOut, EvidenceUpdate, IntegritySummary, UploadError, UploadResponse,
    UploadResult, VerifyOut,
)
from app.schemas.investigation import ChainVerificationOut
from app.security.permissions import InvestigationAccess, require_membership
from app.services import evidence_service as svc
from app.services.evidence_service import IncomingFile, parse_tags

router = APIRouter(prefix="/investigations/{investigation_id}", tags=["evidence"])

Member = Depends(require_membership())


# ------------------------------------------------------------------- upload
@router.post("/evidence", response_model=UploadResponse, status_code=201)
@limiter.limit("60/minute")
def upload_evidence(
    request: Request,
    response: Response,
    files: list[UploadFile] = File(...),
    description: str = Form("", max_length=5000),
    tags: str = Form("", max_length=1000),
    allow_duplicate: bool = Form(False),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    """Upload one or more files (repeat the `files` form field). Each file is validated and
    stored independently; the response lists a result per file. 201 if at least one file was
    stored, 422 if every file was rejected."""
    incoming = [IncomingFile(u.filename, u.content_type, u.file) for u in files]
    outcomes = svc.upload_files(
        db, access, incoming, description=description.strip(), tags=parse_tags(tags),
        allow_duplicate=allow_duplicate, ctx=ctx,
    )
    uploader = access.user.display_name
    results: list[UploadResult] = []
    created = 0
    for o in outcomes:
        if o.evidence is not None:
            created += 1
            results.append(UploadResult(
                filename=o.filename, status="created",
                evidence=EvidenceOut.from_model(o.evidence, uploader), warnings=o.warnings,
            ))
        else:
            results.append(UploadResult(
                filename=o.filename, status="rejected",
                error=UploadError(
                    code=o.code or "REJECTED", message=o.message or "",
                    existing_evidence_id=o.existing_evidence_id,
                ),
                warnings=o.warnings,
            ))
    if created == 0:
        response.status_code = 422
    return UploadResponse(results=results, created=created, rejected=len(results) - created)


# --------------------------------------------------------------------- read
@router.get("/evidence", response_model=Page[EvidenceOut])
def list_evidence(
    params: PageParams = Depends(),
    type_filter: EvidenceType | None = Query(None, alias="type"),
    status_filter: EvidenceStatus | None = Query(None, alias="status"),
    integrity: IntegrityStatus | None = None,
    category: EvidenceCategory | None = None,
    tag: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=200),
    uploaded_by: uuid.UUID | None = None,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_evidence(
        db, access.investigation.id, params, type_filter=type_filter,
        status_filter=status_filter, integrity=integrity, category=category, tag=tag, q=q,
        uploaded_by=uploaded_by,
    )
    return Page[EvidenceOut](
        items=[EvidenceOut.from_model(ev, name) for ev, name in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.get("/evidence/{evidence_id}", response_model=EvidenceOut)
def get_evidence(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    ev, uploader = svc.view_evidence(db, access, evidence_id)
    return EvidenceOut.from_model(ev, uploader)


@router.patch("/evidence/{evidence_id}", response_model=EvidenceOut)
def update_evidence(
    evidence_id: uuid.UUID,
    body: EvidenceUpdate,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    ev, uploader = svc.update_evidence(db, access, evidence_id, body, ctx)
    return EvidenceOut.from_model(ev, uploader)


@router.get("/evidence/{evidence_id}/download", response_model=None)
def download_evidence(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    path, filename = svc.prepare_download(db, access, evidence_id)
    return FileResponse(path, media_type="application/octet-stream", filename=filename)


# ---------------------------------------------------------------- integrity
@router.post("/evidence/{evidence_id}/verify", response_model=VerifyOut)
def verify_evidence(
    evidence_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    r = svc.verify_evidence(db, access, evidence_id, ctx)
    return VerifyOut(
        evidence_id=r.evidence.id, display_id=r.evidence.display_id, result=r.result,
        expected_sha256=r.expected_sha256, actual_sha256=r.actual_sha256,
        expected_size=r.expected_size, actual_size=r.actual_size,
        verified_at=r.verified_at, message=r.message,
    )


@router.get("/integrity", response_model=IntegritySummary)
def integrity(access: InvestigationAccess = Member, db: Session = Depends(get_db)):
    return IntegritySummary(**svc.integrity_summary(db, access.investigation.id))


# ------------------------------------------------------------------ custody
@router.get("/custody", response_model=Page[CustodyEntryOut])
def list_custody(
    params: PageParams = Depends(),
    evidence_id: uuid.UUID | None = None,
    action: str | None = Query(None, max_length=40),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_custody(
        db, access.investigation.id, params, evidence_id=evidence_id, action=action
    )
    return Page[CustodyEntryOut](
        items=[CustodyEntryOut.from_row(e, name, no) for e, name, no in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.get("/evidence/{evidence_id}/custody", response_model=Page[CustodyEntryOut])
def evidence_custody(
    evidence_id: uuid.UUID,
    params: PageParams = Depends(),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_custody(db, access.investigation.id, params, evidence_id=evidence_id)
    return Page[CustodyEntryOut](
        items=[CustodyEntryOut.from_row(e, name, no) for e, name, no in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


@router.post("/custody/verify", response_model=ChainVerificationOut)
def verify_custody(access: InvestigationAccess = Member, db: Session = Depends(get_db)):
    r = svc.verify_chain(db, access.investigation.id)
    return ChainVerificationOut(
        valid=r.valid, entries_checked=r.entries_checked, head_hash=r.head_hash,
        first_invalid_seq=r.first_invalid_seq, reason=r.reason,
    )