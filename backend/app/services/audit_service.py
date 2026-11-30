from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.security.hashchain import (
    GENESIS_HASH, ChainVerification, build_payload, compute_entry_hash, verify_entries,
)

SYSTEM_SCOPE = "system"
_MAX_USER_AGENT = 512


def investigation_scope(investigation_id: uuid.UUID) -> str:
    return f"inv:{investigation_id}"


def _lock_key(scope: str) -> int:
    digest = hashlib.sha256(scope.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def append_audit(
    db: Session,
    *,
    scope: str,
    action: str,
    actor_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: uuid.UUID | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """
    Appends one entry to the hash chain of `scope` inside the caller's transaction.
    The caller commits. An advisory lock serialises writers per scope so the chain
    cannot fork. The timestamp comes from the database clock.
    """
    db.execute(select(func.pg_advisory_xact_lock(_lock_key(scope))))

    last = db.execute(
        select(AuditLog.seq, AuditLog.entry_hash)
        .where(AuditLog.scope == scope)
        .order_by(desc(AuditLog.seq))
        .limit(1)
    ).first()
    seq = 1 if last is None else last.seq + 1
    prev_hash = GENESIS_HASH if last is None else last.entry_hash

    occurred_at = db.scalar(select(func.clock_timestamp()))
    user_agent = user_agent[:_MAX_USER_AGENT] if user_agent else None
    details = details or {}

    entry_hash = compute_entry_hash(
        build_payload(
            scope=scope, seq=seq, prev_hash=prev_hash, occurred_at=occurred_at,
            actor_id=actor_id, action=action, target_type=target_type,
            target_id=target_id, ip=ip, user_agent=user_agent, details=details,
        )
    )
    row = AuditLog(
        scope=scope, seq=seq, actor_id=actor_id, action=action, target_type=target_type,
        target_id=target_id, ip=ip, user_agent=user_agent, details=details,
        occurred_at=occurred_at, prev_hash=prev_hash, entry_hash=entry_hash,
    )
    db.add(row)
    db.flush()
    return row


def verify_scope(db: Session, scope: str) -> ChainVerification:
    stmt = (
        select(AuditLog)
        .where(AuditLog.scope == scope)
        .order_by(AuditLog.seq)
        .execution_options(yield_per=500)
    )
    return verify_entries(db.scalars(stmt))