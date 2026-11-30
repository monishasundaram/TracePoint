"""Hash chain for chain_of_custody entries (one chain per investigation).

Pure functions, no database access. Same canonical-JSON hashing as the audit chain,
with a payload shaped for custody records. See ARCHITECTURE.md section 7 for limitations.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from app.security.hashchain import GENESIS_HASH, ChainVerification
from app.utils.hashing import canonical_json, sha256_hex
from app.utils.time import iso_utc

CUSTODY_PAYLOAD_VERSION = 1


def build_custody_payload(
    *,
    investigation_id: Any,
    seq: int,
    prev_hash: str,
    occurred_at: datetime,
    evidence_id: Any,
    action: str,
    actor_id: Any,
    details: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "v": CUSTODY_PAYLOAD_VERSION,
        "chain": "custody",
        "investigation_id": str(investigation_id),
        "seq": seq,
        "prev_hash": prev_hash,
        "occurred_at": iso_utc(occurred_at),
        "evidence_id": str(evidence_id) if evidence_id is not None else None,
        "action": action,
        "actor_id": str(actor_id) if actor_id is not None else None,
        "details": details or {},
    }


def compute_custody_hash(payload: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(payload))


def verify_custody_entries(entries: Iterable[Any]) -> ChainVerification:
    """Entries must be ordered by seq. Checks contiguity, prev_hash linkage and recomputes
    every hash. Deleting the newest entries is not detectable from the chain alone; compare
    head_hash with an independently recorded value (a generated report embeds it)."""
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
            recomputed = compute_custody_hash(
                build_custody_payload(
                    investigation_id=e.investigation_id, seq=e.seq, prev_hash=e.prev_hash,
                    occurred_at=e.occurred_at, evidence_id=e.evidence_id, action=e.action,
                    actor_id=e.actor_id, details=e.details,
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