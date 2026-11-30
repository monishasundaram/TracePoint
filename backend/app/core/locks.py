from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

BOOTSTRAP_LOCK = 7001
ADMIN_ROLE_LOCK = 7002


def advisory_xact_lock(db: Session, key: int) -> None:
    """Transaction-scoped Postgres advisory lock; released automatically at commit/rollback."""
    db.execute(select(func.pg_advisory_xact_lock(key)))