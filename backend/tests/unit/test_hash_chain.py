import copy
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.security.hashchain import (
    GENESIS_HASH, build_payload, compute_entry_hash, verify_entries,
)
from app.utils.hashing import canonical_json

BASE = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
ACTOR = uuid.UUID(int=1)


def make_chain(n: int = 5):
    entries, prev = [], GENESIS_HASH
    for seq in range(1, n + 1):
        fields = dict(
            scope="inv:test", seq=seq, prev_hash=prev,
            occurred_at=BASE + timedelta(seconds=seq), actor_id=ACTOR,
            action="TEST", target_type="thing", target_id=None, ip=None,
            user_agent=None, details={"n": seq},
        )
        h = compute_entry_hash(build_payload(**fields))
        entries.append(SimpleNamespace(**fields, entry_hash=h))
        prev = h
    return entries


def test_valid_chain():
    r = verify_entries(make_chain(5))
    assert r.valid and r.entries_checked == 5 and r.first_invalid_seq is None


def test_empty_chain_is_valid():
    r = verify_entries([])
    assert r.valid and r.entries_checked == 0 and r.head_hash is None


def test_modified_details_detected_at_that_entry():
    chain = make_chain(5)
    chain[2].details = {"n": 999}
    r = verify_entries(chain)
    assert not r.valid and r.first_invalid_seq == 3


def test_deleted_middle_entry_detected():
    chain = make_chain(5)
    del chain[2]
    r = verify_entries(chain)
    assert not r.valid and r.first_invalid_seq == 3


def test_reordered_entries_detected():
    chain = make_chain(4)
    chain[1], chain[2] = chain[2], chain[1]
    assert not verify_entries(chain).valid


def test_relinked_prev_hash_detected():
    chain = make_chain(4)
    chain[3].prev_hash = GENESIS_HASH
    r = verify_entries(chain)
    assert not r.valid and r.first_invalid_seq == 4


def test_recomputing_one_hash_does_not_hide_edit_from_next_entry():
    chain = make_chain(4)
    chain[1].details = {"n": 42}
    chain[1].entry_hash = compute_entry_hash(build_payload(
        scope=chain[1].scope, seq=2, prev_hash=chain[1].prev_hash,
        occurred_at=chain[1].occurred_at, actor_id=ACTOR, action="TEST",
        target_type="thing", target_id=None, ip=None, user_agent=None, details={"n": 42},
    ))
    r = verify_entries(chain)
    assert not r.valid and r.first_invalid_seq == 3  # entry 3 no longer links to entry 2


def test_same_instant_in_other_timezone_hashes_identically():
    ist = timezone(timedelta(hours=5, minutes=30))
    a = dict(scope="s", seq=1, prev_hash=GENESIS_HASH, actor_id=None, action="A",
             target_type=None, target_id=None, ip=None, user_agent=None, details={})
    h1 = compute_entry_hash(build_payload(occurred_at=BASE, **a))
    h2 = compute_entry_hash(build_payload(occurred_at=BASE.astimezone(ist), **a))
    assert h1 == h2


def test_canonical_json_is_key_order_independent():
    assert canonical_json({"b": 1, "a": [1, 2]}) == canonical_json({"a": [1, 2], "b": 1})


def test_floats_rejected_in_hashed_payload():
    with pytest.raises(ValueError):
        canonical_json({"x": 1.5})
    with pytest.raises(ValueError):
        canonical_json({"nested": {"y": [0.1]}})