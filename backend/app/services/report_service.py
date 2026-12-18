from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.errors import AppError, conflict, not_found
from app.core.pagination import PageParams, paginate
from app.models import Evidence, Investigation, Report
from app.reporting.builder import build_pdf
from app.reporting.data import assemble_report
from app.reporting.sections import REPORT_SECTION_IDS
from app.schemas.reports import ReportCreate
from app.security.permissions import InvestigationAccess
from app.services.audit_service import append_audit, investigation_scope
from app.services.custody_service import append_custody
from app.services.storage import LocalStorage, get_storage
from app.utils.time import utcnow


def _get_report(db: Session, investigation_id: uuid.UUID, report_id: uuid.UUID) -> Report:
    report = db.scalar(select(Report).where(
        Report.id == report_id, Report.investigation_id == investigation_id
    ))
    if report is None:
        raise not_found("Report not found")
    return report


def generate_report(
    db: Session,
    access: InvestigationAccess,
    data: ReportCreate,
    ctx: RequestContext,
) -> Report:
    inv_id = access.investigation.id
    investigation = db.scalar(
        select(Investigation).where(Investigation.id == inv_id).with_for_update()
    )
    if investigation is None or investigation.deleted_at is not None:
        raise not_found("Investigation not found")
    selected_sections = tuple(data.sections) if data.sections else REPORT_SECTION_IDS
    # Canonical section ordering makes the report reproducible regardless of request order.
    selected = set(selected_sections)
    selected_sections = tuple(section for section in REPORT_SECTION_IDS if section in selected)
    report_id = uuid.uuid4()
    title = data.title or f"Investigation report — {investigation.case_number}"
    storage = get_storage()
    storage_key = storage.report_key(inv_id, report_id)
    report = Report(
        id=report_id,
        investigation_id=inv_id,
        generated_by=access.user.id,
        title=title,
        storage_key=storage_key,
        sha256="0" * 64,
        size_bytes=1,
        parameters={
            "sections": list(selected_sections),
            "date_from": data.date_from.isoformat() if data.date_from else None,
            "date_to": data.date_to.isoformat() if data.date_to else None,
        },
        source_snapshot={},
    )
    pdf_written = False
    try:
        db.add(report)
        db.flush()
        db.refresh(report)
        # These writes acquire and hold both append-only chain locks until the
        # report row and PDF are committed, so the embedded heads match generation.
        append_custody(
            db, investigation_id=inv_id, evidence_id=None, action="REPORT_GENERATED",
            actor_id=access.user.id,
            details={"report_id": str(report_id), "title": title, "sections": list(selected_sections)},
        )
        evidence_ids = list(db.scalars(
            select(Evidence.id).where(Evidence.investigation_id == inv_id).order_by(Evidence.evidence_no)
        ))
        for evidence_id in evidence_ids:
            append_custody(
                db, investigation_id=inv_id, evidence_id=evidence_id, action="REPORT_INCLUDED",
                actor_id=access.user.id,
                details={"report_id": str(report_id), "title": title},
            )
        append_audit(
            db, scope=investigation_scope(inv_id), action="REPORT_GENERATED",
            actor_id=access.user.id, target_type="report", target_id=report_id,
            ip=ctx.ip, user_agent=ctx.user_agent,
            details={"title": title, "sections": list(selected_sections), "included_evidence": len(evidence_ids)},
        )

        case, payload, snapshot = assemble_report(
            db, inv_id, report_id=report_id, title=title,
            selected_sections=selected_sections,
            date_from=data.date_from, date_to=data.date_to,
        )
        if not snapshot["chains"]["custody"]["valid"]:
            raise conflict("Custody chain verification failed; a report cannot claim a verified custody head")
        if not snapshot["chains"]["audit"]["valid"]:
            raise conflict("Audit chain verification failed; a report cannot claim a verified audit head")

        generated_at = utcnow()
        snapshot["generated_at"] = generated_at.isoformat()
        snapshot["generated_by"] = access.user.display_name
        case["generated_by"] = access.user.display_name
        pdf_bytes = build_pdf(
            title=title, case=case, sections=payload["sections"],
            graph=payload["graph"], source_snapshot=snapshot,
        )
        digest = hashlib.sha256(pdf_bytes).hexdigest()
        storage.write_derived(storage_key, pdf_bytes)
        pdf_written = True
        report.sha256 = digest
        report.size_bytes = len(pdf_bytes)
        report.parameters = {
            **report.parameters,
            "date_from": data.date_from.isoformat() if data.date_from else None,
            "date_to": data.date_to.isoformat() if data.date_to else None,
        }
        report.source_snapshot = snapshot
        db.flush()
        db.commit()
        return report
    except Exception:
        db.rollback()
        if pdf_written:
            storage.delete_derived(storage_key)
        raise


def list_reports(db: Session, investigation_id: uuid.UUID, params: PageParams):
    stmt = (
        select(Report)
        .where(Report.investigation_id == investigation_id)
        .order_by(Report.generated_at.desc(), Report.id.desc())
    )
    return paginate(db, stmt, params)


def prepare_download(
    db: Session,
    access: InvestigationAccess,
    report_id: uuid.UUID,
    ctx: RequestContext,
    storage: LocalStorage | None = None,
) -> tuple[Path, str]:
    inv_id = access.investigation.id
    report = _get_report(db, inv_id, report_id)
    storage = storage or get_storage()
    try:
        actual_hash, actual_size = storage.hash_file(report.storage_key)
    except FileNotFoundError:
        append_audit(
            db, scope=investigation_scope(inv_id), action="REPORT_FILE_MISSING",
            actor_id=access.user.id, target_type="report", target_id=report.id,
            ip=ctx.ip, user_agent=ctx.user_agent, details={"report_id": str(report.id)},
        )
        db.commit()
        raise AppError("REPORT_FILE_MISSING", "Generated report file is missing", 404)
    if actual_hash != report.sha256 or actual_size != report.size_bytes:
        append_audit(
            db, scope=investigation_scope(inv_id), action="REPORT_INTEGRITY_MISMATCH",
            actor_id=access.user.id, target_type="report", target_id=report.id,
            ip=ctx.ip, user_agent=ctx.user_agent,
            details={
                "report_id": str(report.id), "expected_sha256": report.sha256,
                "actual_sha256": actual_hash, "expected_size": report.size_bytes,
                "actual_size": actual_size,
            },
        )
        db.commit()
        raise AppError("REPORT_INTEGRITY_MISMATCH", "Generated report failed its stored hash check", 409)

    append_custody(
        db, investigation_id=inv_id, evidence_id=None, action="REPORT_DOWNLOADED",
        actor_id=access.user.id,
        details={"report_id": str(report.id), "sha256": report.sha256},
    )
    append_audit(
        db, scope=investigation_scope(inv_id), action="REPORT_DOWNLOADED",
        actor_id=access.user.id, target_type="report", target_id=report.id,
        ip=ctx.ip, user_agent=ctx.user_agent, details={"sha256": report.sha256},
    )
    db.commit()
    return storage.resolve(report.storage_key), f"tracepoint-report-{report.id}.pdf"
