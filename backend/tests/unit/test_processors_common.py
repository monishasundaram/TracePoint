from fractions import Fraction

import pytest

from app.processors.common import (
    ChunkBuilder, ProcessingError, ProcessingResult, clean_text, json_safe, parse_pdf_date,
)
from app.processors.registry import get_processor


def test_json_safe_handles_hostile_and_awkward_values():
    assert json_safe(float("nan")) == "nan" and json_safe(float("inf")) == "inf"
    assert json_safe(Fraction(1, 4)) == 0.25
    assert json_safe(b"\x01\x02") == "0102"
    assert json_safe(b"x" * 100) == {"binary_bytes": 100}
    assert json_safe("a\x00b") == "ab"
    assert json_safe("bad\ud800surrogate") == "bad\ufffdsurrogate"
    assert json_safe({1: (1, 2), "k": None}) == {"1": [1, 2], "k": None}
    assert json_safe("x" * 5000).endswith("…") and len(json_safe("x" * 5000)) == 2001
    deep = cur = []
    for _ in range(50):
        nxt = []
        cur.append(nxt)
        cur = nxt
    json_safe(deep)  # must not recurse forever


def test_clean_text_removes_nul_and_surrogates():
    assert clean_text("a\x00\ud800b") == "a\ufffdb"


def test_chunk_builder_budget_and_truncation_flag():
    b = ChunkBuilder(max_chars=25)
    assert b.add({"n": 1}, "x" * 10) and b.add({"n": 2}, "y" * 10)
    assert not b.add({"n": 3}, "z" * 10)
    assert b.truncated and len(b.chunks) == 2 and b.chars == 20
    assert not b.add({"n": 4}, "a")  # stays closed once truncated
    result = ProcessingResult()
    b.finish(result, "demo")
    assert result.warnings and any(m.key == "index_truncated" and m.value is True for m in result.metadata)


def test_chunk_builder_skips_blank_content():
    b = ChunkBuilder(max_chars=100)
    assert b.add({"n": 1}, "\n\n   \n") is True
    assert b.chunks == []


def test_parse_pdf_date_variants():
    p = parse_pdf_date("D:20260101120000+05'30'")
    assert p == {"raw": "D:20260101120000+05'30'", "iso": "2026-01-01T12:00:00+05:30", "tz_basis": "explicit_offset"}
    assert parse_pdf_date("D:20260101120000Z")["iso"] == "2026-01-01T12:00:00+00:00"
    assert parse_pdf_date("D:20260101120000-08'00'")["iso"] == "2026-01-01T12:00:00-08:00"
    naive = parse_pdf_date("D:20260315")
    assert naive["iso"] == "2026-03-15T00:00:00" and naive["tz_basis"] == "none"
    assert parse_pdf_date("D:2026")["iso"] == "2026-01-01T00:00:00"


def test_parse_pdf_date_rejects_invalid():
    for bad in (None, "", "yesterday", "D:20261301", "D:20260230", "20260101", "D:2026010125"):
        assert parse_pdf_date(bad) is None, bad


def test_registry_covers_every_supported_type_and_rejects_unknown():
    for t in ("pdf", "jpeg", "png", "csv", "json", "txt"):
        p = get_processor(t)
        assert p.name and p.version
    with pytest.raises(ProcessingError) as exc:
        get_processor("exe")
    assert exc.value.code == "UNSUPPORTED_TYPE" and exc.value.unsupported