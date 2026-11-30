import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.security.custody_chain import (
    build_custody_payload, compute_custody_hash, verify_custody_entries,
)
from app.security.hashchain import GENESIS_HASH

INV = uuid.UUID(int=7)
ACTOR = uuid.UUID(int=1)
EV = uuid.UUID(int=99)
BASE = datetime(2026, 11, 30, 9, 0, 0, 123456, tzinfo=timezone.utc)


def make_chain(n=5):
    entries, prev = [], GENESIS_HASH
    for seq in range(1, n + 1):
        f = dict(
            investigation_id=INV, seq=seq, prev_hash=prev,
            occurred_at=BASE + timedelta(seconds=seq),
            evidence_id=EV if seq % 2 else None,
            action="UPLOADED" if seq == 1 else "ACCESSED", actor_id=ACTOR,
            details={"sha256": "ab" * 32, "n": seq},
        )
        h = compute_custody_hash(build_custody_payload(**f))
        entries.append(SimpleNamespace(**f, entry_hash=h))
        prev = h
    return entries


def test_valid_chain_and_head():
    chain = make_chain(5)
    r = verify_custody_entries(chain)
    assert r.valid and r.entries_checked == 5 and r.head_hash == chain[-1].entry_hash


def test_empty_chain_valid():
    r = verify_custody_entries([])
    assert r.valid and r.entries_checked == 0 and r.head_hash is None


def test_changed_details_detected_at_entry():
    chain = make_chain()
    chain[1].details = {"sha256": "cd" * 32, "n": 2}
    r = verify_custody_entries(chain)
    assert not r.valid and r.first_invalid_seq == 2 and "changed" in r.reason


def test_changed_action_or_evidence_or_actor_detected():
    for field, value in (("action", "DELETED"), ("evidence_id", uuid.UUID(int=5)), ("actor_id", uuid.UUID(int=2))):
        chain = make_chain()
        setattr(chain[2], field, value)
        r = verify_custody_entries(chain)
        assert not r.valid and r.first_invalid_seq == 3, field


def test_deleted_entry_reorder_and_relink_detected():
    chain = make_chain()
    del chain[2]
    assert verify_custody_entries(chain).first_invalid_seq == 3

    chain = make_chain(4)
    chain[1], chain[2] = chain[2], chain[1]
    assert not verify_custody_entries(chain).valid

    chain = make_chain(4)
    chain[3].prev_hash = GENESIS_HASH
    assert verify_custody_entries(chain).first_invalid_seq == 4


def test_chain_is_bound_to_its_investigation():
    chain = make_chain(3)
    chain[0].investigation_id = uuid.UUID(int=8)
    assert not verify_custody_entries(chain).valid


def test_custody_and_audit_hashes_cannot_be_confused():
    payload = build_custody_payload(
        investigation_id=INV, seq=1, prev_hash=GENESIS_HASH, occurred_at=BASE,
        evidence_id=None, action="X", actor_id=ACTOR, details={},
    )
    assert payload["chain"] == "custody"


def test_float_in_details_is_reported_not_raised():
    chain = make_chain(2)
    chain[1].details = {"x": 1.5}
    r = verify_custody_entries(chain)
    assert not r.valid and r.first_invalid_seq == 2 and "not hashable" in r.reason