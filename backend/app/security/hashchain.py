from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.utils.hashing import canonical_json, sha256_hex
from app.utils.time import iso_utc

GENESIS_HASH = "0" * 64
PAYLOAD_VERSION = 1


def build_payload(
    *,
    scope: str,
    seq: int,
    prev_hash: str,
    occurred_at: datetime,
    actor_id: Any,
    action: str,
    target_type: str | None,
    target_id: Any,
    ip: str | None,
    user_agent: str | None,
    details: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "v": PAYLOAD_VERSION,
        "scope": scope,
        "seq": seq,
        "prev_hash": prev_hash,
        "occurred_at": iso_utc(occurred_at),
        "actor_id": str(actor_id) if actor_id is not None else None,
        "action": action,
        "target_type": target_type,
        "target_id": str(target_id) if target_id is not None else None,
        "ip": ip,
        "user_agent": user_agent,
        "details": details or {},
    }


def compute_entry_hash(payload: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(payload))


@dataclass(frozen=True)
class ChainVerification:
    valid: bool
    entries_checked: int
    head_hash: str | None
    first_invalid_seq: int | None = None
    reason: str | None = None


def verify_entries(entries: Iterable[Any]) -> ChainVerification:
    """
    Verify entries ordered by seq. Checks contiguity, prev_hash linkage and
    recomputes every entry hash.

    Limitation: deletion of the *last* entries cannot be detected from the chain
    alone. Compare head_hash against an independently recorded value (for example
    the chain head embedded in a generated report).
    """
    expected_seq = 1
    prev = GENESIS_HASH
    head: str | None = None
    checked = 0

    for e in entries:
        if e.seq != expected_seq:
            return ChainVerification(
                False, checked, head, expected_seq,
                f"sequence gap or reorder: expected {expected_seq}, found {e.seq}",
            )
        if e.prev_hash != prev:
            return ChainVerification(
                False, checked, head, e.seq, "prev_hash does not match the preceding entry"
            )
        try:
            recomputed = compute_entry_hash(
                build_payload(
                    scope=e.scope, seq=e.seq, prev_hash=e.prev_hash,
                    occurred_at=e.occurred_at, actor_id=e.actor_id, action=e.action,
                    target_type=e.target_type, target_id=e.target_id, ip=e.ip,
                    user_agent=e.user_agent, details=e.details,
                )
            )
        except ValueError as exc:
            return ChainVerification(False, checked, head, e.seq, f"entry not hashable: {exc}")
        if recomputed != e.entry_hash:
            return ChainVerification(
                False, checked, head, e.seq,
                "stored entry_hash differs from the recomputed hash (entry content changed)",
            )
        prev = e.entry_hash
        head = e.entry_hash
        expected_seq += 1
        checked += 1

    return ChainVerification(True, checked, head)