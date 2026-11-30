from __future__ import annotations

import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.errors import AppError, conflict, not_found
from app.core.locks import ADMIN_ROLE_LOCK, advisory_xact_lock
from app.core.pagination import PageParams, paginate
from app.models import ROLE_ADMINISTRATOR, Role, User, user_roles
from app.repositories import user_repo
from app.schemas.user import AdminUserUpdate
from app.security.passwords import hash_password, validate_password_policy, verify_password
from app.services.audit_service import SYSTEM_SCOPE, append_audit
from app.services.auth_service import policy_error, revoke_all_for_user
from app.utils.text import like_pattern


def update_profile(db: Session, user: User, display_name: str, ctx: RequestContext) -> User:
    if display_name != user.display_name:
        old = user.display_name
        user.display_name = display_name
        append_audit(
            db, scope=SYSTEM_SCOPE, action="USER_PROFILE_UPDATED", actor_id=user.id,
            target_type="user", target_id=user.id, ip=ctx.ip, user_agent=ctx.user_agent,
            details={"display_name": {"from": old, "to": display_name}},
        )
        db.commit()
        db.refresh(user)
    return user


def change_password(
    db: Session, user: User, current_password: str, new_password: str, ctx: RequestContext
) -> None:
    if not verify_password(user.password_hash, current_password):
        raise AppError("INVALID_CURRENT_PASSWORD", "Current password is incorrect", 400)
    problems = validate_password_policy(new_password, user.email)
    if new_password == current_password:
        problems.append("must differ from the current password")
    if problems:
        raise policy_error(problems)

    user.password_hash = hash_password(new_password)
    user.failed_login_count = 0
    revoke_all_for_user(db, user.id)
    append_audit(
        db, scope=SYSTEM_SCOPE, action="PASSWORD_CHANGED", actor_id=user.id,
        target_type="user", target_id=user.id, ip=ctx.ip, user_agent=ctx.user_agent,
    )
    db.commit()


def list_users(
    db: Session, params: PageParams, *, q: str | None, role: str | None, is_active: bool | None
) -> tuple[list[User], int]:
    stmt = select(User)
    if q:
        pat = like_pattern(q.strip())
        stmt = stmt.where(or_(User.email.ilike(pat, escape="\\"), User.display_name.ilike(pat, escape="\\")))
    if role:
        stmt = (
            stmt.join(user_roles, user_roles.c.user_id == User.id)
            .join(Role, Role.id == user_roles.c.role_id)
            .where(Role.name == role)
        )
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    return paginate(db, stmt.order_by(User.created_at, User.id), params)


def search_users(db: Session, q: str, limit: int = 10) -> list[User]:
    pat = like_pattern(q.strip())
    stmt = (
        select(User)
        .where(User.is_active.is_(True))
        .where(or_(User.email.ilike(pat, escape="\\"), User.display_name.ilike(pat, escape="\\")))
        .order_by(User.display_name)
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


def admin_update_user(
    db: Session, actor: User, user_id: uuid.UUID, data: AdminUserUpdate, ctx: RequestContext
) -> User:
    advisory_xact_lock(db, ADMIN_ROLE_LOCK)
    target = db.execute(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if target is None:
        raise not_found("User not found")

    new_active = target.is_active if data.is_active is None else data.is_active
    new_admin = target.is_admin if data.role is None else data.role == ROLE_ADMINISTRATOR
    if target.is_active and target.is_admin and not (new_active and new_admin):
        if user_repo.count_active_admins(db, exclude_user_id=target.id) == 0:
            raise conflict("Cannot demote or deactivate the last active administrator")

    changes: dict[str, dict[str, object]] = {}
    if data.is_active is not None and data.is_active != target.is_active:
        changes["is_active"] = {"from": target.is_active, "to": data.is_active}
        target.is_active = data.is_active
        if not data.is_active:
            revoke_all_for_user(db, target.id)
    if data.role is not None and (data.role == ROLE_ADMINISTRATOR) != target.is_admin:
        changes["role"] = {"from": ",".join(target.role_names), "to": data.role}
        target.roles = [user_repo.get_role(db, data.role)]

    if not changes:
        return target

    db.flush()
    append_audit(
        db, scope=SYSTEM_SCOPE, action="USER_UPDATED_BY_ADMIN", actor_id=actor.id,
        target_type="user", target_id=target.id, ip=ctx.ip, user_agent=ctx.user_agent,
        details={"changes": changes},
    )
    db.commit()
    db.refresh(target)
    return target
