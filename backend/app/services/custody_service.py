from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models.custody import ChainOfCustody
from app.security.custody_chain import (
    build_custody_payload, compute_custody_hash, verify_custody_entries,
)
from app.security.hashchain import GENESIS_HASH, ChainVerification


def _lock_key(investigation_id: uuid.UUID) -> int:
    digest = hashlib.sha256(f"custody:{investigation_id}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def append_custody(
    db: Session,
    *,
    investigation_id: uuid.UUID,
    evidence_id: uuid.UUID | None,
    action: str,
    actor_id: uuid.UUID,
    details: dict[str, Any] | None = None,
) -> ChainOfCustody:
    """Appends one entry to the custody chain of an investigation inside the caller's
    transaction (the caller commits). Lock order across the codebase is always:
    investigation row -> custody advisory lock -> audit advisory lock."""
    db.execute(select(func.pg_advisory_xact_lock(_lock_key(investigation_id))))

    last = db.execute(
        select(ChainOfCustody.seq, ChainOfCustody.entry_hash)
        .where(ChainOfCustody.investigation_id == investigation_id)
        .order_by(desc(ChainOfCustody.seq))
        .limit(1)
    ).first()
    seq = 1 if last is None else last.seq + 1
    prev_hash = GENESIS_HASH if last is None else last.entry_hash

    occurred_at = db.scalar(select(func.clock_timestamp()))
    details = details or {}
    entry_hash = compute_custody_hash(
        build_custody_payload(
            investigation_id=investigation_id, seq=seq, prev_hash=prev_hash,
            occurred_at=occurred_at, evidence_id=evidence_id, action=action,
            actor_id=actor_id, details=details,
        )
    )
    row = ChainOfCustody(
        investigation_id=investigation_id, evidence_id=evidence_id, seq=seq, action=action,
        actor_id=actor_id, occurred_at=occurred_at, details=details,
        prev_hash=prev_hash, entry_hash=entry_hash,
    )
    db.add(row)
    db.flush()
    return row


def verify_custody_chain(db: Session, investigation_id: uuid.UUID) -> ChainVerification:
    stmt = (
        select(ChainOfCustody)
        .where(ChainOfCustody.investigation_id == investigation_id)
        .order_by(ChainOfCustody.seq)
        .execution_options(yield_per=500)
    )
    return verify_custody_entries(db.scalars(stmt))