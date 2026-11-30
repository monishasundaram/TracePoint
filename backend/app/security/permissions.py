from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import forbidden, not_found, unauthenticated
from app.models import Investigation, InvestigationMember, MemberRole, User
from app.security.tokens import decode_access_token

logger = logging.getLogger("tracepoint.authz")
_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise unauthenticated()
    claims = decode_access_token(creds.credentials)
    try:
        user_id = uuid.UUID(claims["sub"])
    except (KeyError, ValueError):
        raise unauthenticated("Invalid access token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthenticated("Account not found or deactivated")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise forbidden("Administrator role required")
    return user


@dataclass
class InvestigationAccess:
    investigation: Investigation
    member_role: MemberRole
    user: User


def require_membership(min_role: MemberRole = MemberRole.member):
    """
    Dependency factory for every route under /investigations/{investigation_id}/...
    Non-members and missing/deleted investigations both get 404 so existence is not leaked.
    No administrator bypass: evidence access is membership-only (ARCHITECTURE D4).
    """

    def dependency(
        investigation_id: uuid.UUID,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> InvestigationAccess:
        investigation = db.get(Investigation, investigation_id)
        if investigation is None or investigation.deleted_at is not None:
            raise not_found("Investigation not found")
        membership = db.get(InvestigationMember, (investigation_id, user.id))
        if membership is None:
            logger.warning(
                "non-member access attempt",
                extra={"user_id": str(user.id), "path": f"/investigations/{investigation_id}"},
            )
            raise not_found("Investigation not found")
        if min_role == MemberRole.lead and membership.member_role != MemberRole.lead:
            raise forbidden("Investigation lead role required")
        return InvestigationAccess(investigation, membership.member_role, user)

    dependency.__tracepoint_membership__ = True  # lets a test verify every route is protected
    return dependency