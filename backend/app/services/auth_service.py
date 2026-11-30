from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import RequestContext
from app.core.errors import AppError, conflict, unauthenticated
from app.core.locks import BOOTSTRAP_LOCK, advisory_xact_lock
from app.models import ROLE_ADMINISTRATOR, ROLE_INVESTIGATOR, RefreshToken, User
from app.repositories import user_repo
from app.security.passwords import (
    hash_password, password_needs_rehash, validate_password_policy, verify_password,
)
from app.security.tokens import create_access_token, hash_refresh_token, new_refresh_token
from app.services.audit_service import SYSTEM_SCOPE, append_audit
from app.utils.hashing import sha256_hex
from app.utils.time import utcnow

# Computed once so unknown-email logins cost the same as wrong-password logins.
_DUMMY_HASH = hash_password("tracepoint-timing-equalisation")


@dataclass
class AuthResult:
    user: User
    access_token: str
    expires_in: int
    refresh_token: str


def policy_error(problems: list[str]) -> AppError:
    return AppError(
        "VALIDATION_ERROR",
        "Password does not meet the policy",
        422,
        [{"field": "password", "issue": p} for p in problems],
    )


def _invalid_credentials() -> AppError:
    return AppError(
        "INVALID_CREDENTIALS", "Invalid email or password", 401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _new_refresh_row(db: Session, user_id: uuid.UUID, family_id: uuid.UUID) -> str:
    raw, token_hash = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user_id,
            family_id=family_id,
            token_hash=token_hash,
            expires_at=utcnow() + timedelta(days=get_settings().refresh_token_days),
        )
    )
    return raw


def revoke_all_for_user(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def _revoke_family(db: Session, family_id: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def register_user(
    db: Session, *, email: str, display_name: str, password: str, ctx: RequestContext
) -> User:
    settings = get_settings()
    email = email.strip().lower()

    problems = validate_password_policy(password, email)
    if problems:
        raise policy_error(problems)

    if settings.allow_bootstrap_admin:
        advisory_xact_lock(db, BOOTSTRAP_LOCK)
    if user_repo.get_by_email(db, email) is not None:
        raise conflict("An account with this email already exists")

    make_admin = settings.allow_bootstrap_admin and user_repo.count_users(db) == 0
    role_name = ROLE_ADMINISTRATOR if make_admin else ROLE_INVESTIGATOR

    user = User(email=email, display_name=display_name, password_hash=hash_password(password))
    user.roles = [user_repo.get_role(db, role_name)]
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("An account with this email already exists")

    append_audit(
        db, scope=SYSTEM_SCOPE, action="USER_REGISTERED", actor_id=user.id,
        target_type="user", target_id=user.id, ip=ctx.ip, user_agent=ctx.user_agent,
        details={"role": role_name},
    )
    db.commit()
    db.refresh(user)
    return user


def login(db: Session, *, email: str, password: str, ctx: RequestContext) -> AuthResult:
    settings = get_settings()
    email = email.strip().lower()
    now = utcnow()
    user = user_repo.get_by_email(db, email)

    if user is None:
        verify_password(_DUMMY_HASH, password)
        append_audit(
            db, scope=SYSTEM_SCOPE, action="LOGIN_FAILED", ip=ctx.ip, user_agent=ctx.user_agent,
            details={"reason": "unknown_account", "email_sha256": sha256_hex(email.encode())},
        )
        db.commit()
        raise _invalid_credentials()

    if user.locked_until is not None and user.locked_until > now:
        retry_after = int((user.locked_until - now).total_seconds()) + 1
        raise AppError(
            "ACCOUNT_LOCKED", "Too many failed sign-in attempts. Try again later.", 429,
            headers={"Retry-After": str(retry_after)},
        )

    password_ok = verify_password(user.password_hash, password)
    if not password_ok or not user.is_active:
        user.failed_login_count += 1
        append_audit(
            db, scope=SYSTEM_SCOPE, action="LOGIN_FAILED", actor_id=user.id,
            ip=ctx.ip, user_agent=ctx.user_agent,
            details={"reason": "bad_password" if user.is_active else "inactive_account"},
        )
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
            user.failed_login_count = 0
            append_audit(
                db, scope=SYSTEM_SCOPE, action="ACCOUNT_LOCKED", actor_id=user.id,
                target_type="user", target_id=user.id, ip=ctx.ip, user_agent=ctx.user_agent,
                details={"lock_minutes": settings.login_lock_minutes},
            )
        db.commit()  # persist the failure state before raising
        raise _invalid_credentials()

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now

    access, expires_in = create_access_token(user.id, user.role_names)
    raw_refresh = _new_refresh_row(db, user.id, uuid.uuid4())
    append_audit(
        db, scope=SYSTEM_SCOPE, action="LOGIN_SUCCEEDED", actor_id=user.id,
        ip=ctx.ip, user_agent=ctx.user_agent,
    )
    db.commit()
    db.refresh(user)
    return AuthResult(user, access, expires_in, raw_refresh)


def refresh_session(db: Session, *, raw_token: str, ctx: RequestContext) -> AuthResult:
    row = db.execute(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(raw_token))
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise unauthenticated("Invalid refresh token", code="INVALID_REFRESH_TOKEN")

    now = utcnow()
    if row.revoked_at is not None:
        # A rotated/revoked token was presented again: assume theft, kill the whole family.
        _revoke_family(db, row.family_id)
        append_audit(
            db, scope=SYSTEM_SCOPE, action="REFRESH_TOKEN_REUSE_DETECTED", actor_id=row.user_id,
            ip=ctx.ip, user_agent=ctx.user_agent, details={"family_id": str(row.family_id)},
        )
        db.commit()
        raise unauthenticated("Invalid refresh token", code="INVALID_REFRESH_TOKEN")

    if row.expires_at <= now:
        raise unauthenticated("Refresh token expired", code="INVALID_REFRESH_TOKEN")

    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        _revoke_family(db, row.family_id)
        db.commit()
        raise unauthenticated("Account not found or deactivated")

    row.revoked_at = now
    new_raw = _new_refresh_row(db, user.id, row.family_id)
    access, expires_in = create_access_token(user.id, user.role_names)
    db.commit()
    return AuthResult(user, access, expires_in, new_raw)


def logout(db: Session, *, raw_token: str, ctx: RequestContext) -> None:
    row = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    )
    if row is None:
        return
    _revoke_family(db, row.family_id)
    append_audit(
        db, scope=SYSTEM_SCOPE, action="LOGOUT", actor_id=row.user_id,
        ip=ctx.ip, user_agent=ctx.user_agent,
    )
    db.commit()