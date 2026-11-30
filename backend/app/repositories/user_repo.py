from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ROLE_ADMINISTRATOR, Role, User, user_roles


def get_by_email(db: Session, email: str) -> User | None:
    # Emails are stored lower-cased and looked up lower-cased (see services).
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def get_role(db: Session, name: str) -> Role:
    return db.execute(select(Role).where(Role.name == name)).scalar_one()


def count_users(db: Session) -> int:
    return db.scalar(select(func.count(User.id))) or 0


def count_active_admins(db: Session, exclude_user_id: uuid.UUID | None = None) -> int:
    stmt = (
        select(func.count(User.id))
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(Role.name == ROLE_ADMINISTRATOR, User.is_active.is_(True))
    )
    if exclude_user_id is not None:
        stmt = stmt.where(User.id != exclude_user_id)
    return db.scalar(stmt) or 0