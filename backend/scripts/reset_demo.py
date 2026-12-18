"""Soft-delete explicitly synthetic investigations; never hard-delete data.

By default this is a dry run. Pass --apply to archive and soft-delete only
rows whose is_synthetic flag is true. Audit records are written via services.
Run from backend/: python -m scripts.reset_demo --apply
"""
from __future__ import annotations

import argparse

from sqlalchemy import select

from app.core.context import RequestContext
from app.core.db import SessionLocal
from app.models import Investigation, InvestigationMember, MemberRole, User
from app.security.permissions import InvestigationAccess
from app.services.investigation_service import archive_investigation, delete_investigation


def main() -> None:
    parser = argparse.ArgumentParser(description="Safely reset synthetic TRACEPOINT demo cases")
    parser.add_argument("--apply", action="store_true", help="archive and soft-delete matching synthetic cases")
    args = parser.parse_args()

    with SessionLocal() as db:
        cases = list(db.scalars(
            select(Investigation)
            .where(Investigation.is_synthetic.is_(True), Investigation.deleted_at.is_(None))
            .order_by(Investigation.created_at, Investigation.id)
        ).all())
        if not cases:
            print("No undeleted synthetic investigations found.")
            return
        if not args.apply:
            print(f"Dry run: {len(cases)} synthetic investigation(s) would be soft-deleted:")
            for case in cases:
                print(f"  {case.case_number} | {case.title} | {case.id}")
            print("No changes made. Re-run with --apply to archive and soft-delete these rows.")
            return

        context = RequestContext(user_agent="tracepoint-reset-demo-script")
        for case in cases:
            membership = db.get(InvestigationMember, (case.id, case.created_by))
            user = db.get(User, case.created_by)
            if membership is None or membership.member_role != MemberRole.lead or user is None:
                raise RuntimeError(
                    f"Refusing to change {case.id}: its creator is not an available investigation lead"
                )
            access = InvestigationAccess(case, MemberRole.lead, user)
            if case.status.value != "archived":
                archive_investigation(db, access, context)
            delete_investigation(db, access, context)
            print(f"Soft-deleted synthetic case {case.case_number} ({case.id}); retained records and files.")
        print(f"Reset complete: {len(cases)} synthetic investigation(s) soft-deleted. No files were removed.")


if __name__ == "__main__":
    main()
