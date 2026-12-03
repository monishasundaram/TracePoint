import json
from datetime import datetime, timezone

import pytest

from app.timeline_engine import extract as extract_module
from app.timeline_engine.extract import ExtractionError, extract_events

UTC = timezone.utc
EVID = "11111111-1111-1111-1111-111111111111"


def run(tmp_path, kind, content, mapping, config=None, filename=None):
    p = tmp_path / "blob"
    p.write_bytes(content if isinstance(content, bytes) else content.encode())
    name = filename or {"csv": "log.csv", "json": "log.json", "txt": "log.txt"}[kind]
    return extract_events(p, detected_type=kind, filename=name, evidence_id=EVID, label="EV-0001",
                          mapping=mapping, config=config or {})


def utc(*a):
    return datetime(*a, tzinfo=UTC)


CSV = (
    "ts,user,note\n"
    "2026-01-02 08:30:00,alice,login ok\n"
    "2026-01-02 08:31:00,bob,\"multi\nline\"\n"
    "\n"
    "not a date,carol,bad ts\n"
    "2026-01-02 08:33:00,dave\n"
    ",erin,no ts\n"
)
CSV_MAP = {"timestamp_field": "ts", "timezone": "Asia/Kolkata", "title_field": "user", "description_fields": ["note"]}


def test_csv_events_carry_time_title_description_locator_and_raw_record(tmp_path):
    r = run(tmp_path, "csv", CSV, CSV_MAP)
    assert [e.parsed.status for e in r.events] == ["parsed", "parsed", "invalid", "parsed", "missing"]
    assert r.status_counts == {"parsed": 3, "missing": 1, "ambiguous": 0, "invalid": 1}
    first = r.events[0]
    assert first.parsed.utc == utc(2026, 1, 2, 3, 0) and first.parsed.original_tz == "Asia/Kolkata"
    assert first.parsed.original_text == "2026-01-02 08:30:00" and first.parsed.tz_basis == "configured"
    assert first.title == "alice" and first.description == "note: login ok"
    assert first.source_locator == {"row": 1}
    assert first.raw_record == {"ts": "2026-01-02 08:30:00", "user": "alice", "note": "login ok"}
    assert r.events[1].raw_record["note"] == "multi\nline"
    assert r.events[3].description == "" and r.events[3].title == "dave"  # short row: note cell absent
    assert [e.source_locator["row"] for e in r.events] == [1, 2, 3, 4, 5]  # blank lines are not counted
    assert any("invalid timestamps" in w for w in r.warnings) and any("no timestamp value" in w for w in r.warnings)


def test_event_identity_is_the_position_so_changing_the_mapping_updates_not_duplicates(tmp_path):
    a = run(tmp_path, "csv", CSV, CSV_MAP)
    b = run(tmp_path, "csv", CSV, {**CSV_MAP, "timezone": "UTC"})
    keys_a = [e.dedupe_key for e in a.events]
    assert keys_a == [e.dedupe_key for e in b.events] and len(set(keys_a)) == 5
    assert a.events[0].parsed.utc != b.events[0].parsed.utc  # the instant changed, the identity did not
    other = extract_events(tmp_path / "blob", detected_type="csv", filename="log.csv",
                           evidence_id="22222222-2222-2222-2222-222222222222", label="EV-0002",
                           mapping=CSV_MAP, config={})
    assert other.events[0].dedupe_key != keys_a[0]  # different evidence, different identity


def test_csv_default_title_and_unknown_columns(tmp_path):
    r = run(tmp_path, "csv", "ts,x\n2026-01-02T03:04:05Z,1\n", {"timestamp_field": "ts"})
    assert r.events[0].title == "EV-0001 row 1"
    for bad in ({"timestamp_field": "nope"}, {"timestamp_field": "ts", "title_field": "ghost"},
                {"timestamp_field": "ts", "description_fields": ["ghost"]}):
        with pytest.raises(ExtractionError) as exc:
            run(tmp_path, "csv", "ts,x\n2026-01-02T03:04:05Z,1\n", bad)
        assert exc.value.code == "MAPPING_FIELD_MISSING"


def test_csv_ambiguous_dates_are_kept_but_not_placed_on_the_timeline(tmp_path):
    csv_text = "d,x\n03/04/2026,a\n05/06/2026,b\n"
    r = run(tmp_path, "csv", csv_text, {"timestamp_field": "d"})
    assert [e.parsed.status for e in r.events] == ["ambiguous", "ambiguous"]
    assert all(e.parsed.utc is None for e in r.events) and any("date_order" in w for w in r.warnings)
    r = run(tmp_path, "csv", csv_text, {"timestamp_field": "d", "date_order": "dmy"})
    assert r.events[0].parsed.utc == utc(2026, 4, 3)


def test_csv_without_header_uses_generated_column_names(tmp_path):
    r = run(tmp_path, "csv", "2026-01-02T00:00:00Z,x\n2026-01-03T00:00:00Z,y\n",
            {"timestamp_field": "col_1"}, config={"has_header": False})
    assert len(r.events) == 2 and r.events[0].parsed.utc == utc(2026, 1, 2)


def test_csv_with_no_rows_is_an_error(tmp_path):
    with pytest.raises(ExtractionError) as exc:
        run(tmp_path, "csv", "\n\n", {"timestamp_field": "ts"})
    assert exc.value.code == "CORRUPT_FILE"


EVENTS = [
    {"timestamp": "2026-01-02T03:04:05Z", "user": "alice", "meta": {"time": 1767323045, "ip": "10.0.0.1"}},
    {"timestamp": "2026-01-02T03:05:05Z", "user": "bob", "meta": {"time": 1767323105, "ip": "10.0.0.2"}},
    {"user": "carol"},
    "not an object",
]


def test_json_array_with_nested_dotted_fields(tmp_path):
    r = run(tmp_path, "json", json.dumps(EVENTS), {"timestamp_field": "meta.time", "title_field": "user",
                                                    "description_fields": ["meta.ip", "timestamp"]})
    statuses = [e.parsed.status for e in r.events]
    assert statuses == ["parsed", "parsed", "missing", "missing"]
    assert r.events[0].parsed.utc == datetime.fromtimestamp(1767323045, UTC)
    assert r.events[0].title == "alice" and r.events[0].description == "meta.ip: 10.0.0.1\ntimestamp: 2026-01-02T03:04:05Z"
    assert r.events[0].source_locator == {"record": 0} and r.events[3].raw_record == "not an object"
    assert r.events[3].title == "EV-0001 record 3"


def test_json_object_root_uses_largest_list_or_the_given_path(tmp_path):
    doc = {"small": [{"a": 1}], "events": EVENTS[:2], "version": 3}
    r = run(tmp_path, "json", json.dumps(doc), {"timestamp_field": "timestamp"})
    assert len(r.events) == 2 and r.events[0].source_locator == {"record": 0, "pointer": "/events"}
    r = run(tmp_path, "json", json.dumps(doc), {"timestamp_field": "a", "record_path": "/small"})
    assert len(r.events) == 1 and r.events[0].source_locator["pointer"] == "/small"
    for bad in ({"record_path": "/nope"}, {"record_path": "/version"}):
        with pytest.raises(ExtractionError) as exc:
            run(tmp_path, "json", json.dumps(doc), {"timestamp_field": "a", **bad})
        assert exc.value.code == "MAPPING_FIELD_MISSING"


def test_json_without_records_and_jsonl(tmp_path):
    for content in ('{"a": 1}', "42"):
        with pytest.raises(ExtractionError) as exc:
            run(tmp_path, "json", content, {"timestamp_field": "a"})
        assert exc.value.code == "NO_RECORDS"
    jl = "\n".join(json.dumps(e) for e in EVENTS[:2]) + "\n\n"
    r = run(tmp_path, "json", jl, {"timestamp_field": "timestamp"}, filename="log.jsonl")
    assert len(r.events) == 2 and all(e.parsed.status == "parsed" for e in r.events)
    with pytest.raises(ExtractionError):
        run(tmp_path, "json", "[1, 2]", {"timestamp_field": "x", "record_path": "/events"})


def test_json_hostile_content_and_huge_records(tmp_path):
    doc = [{"timestamp": "2026-01-02T03:04:05Z", "a\u0000b": "v\u0000", "blob": "x" * 30000}]
    r = run(tmp_path, "json", json.dumps(doc), {"timestamp_field": "timestamp"})
    raw = r.events[0].raw_record
    assert raw["truncated"] is True and "\x00" not in json.dumps(raw)
    small = [{"timestamp": "2026-01-02T03:04:05Z", "a\u0000b": "v\u0000"}]
    raw = run(tmp_path, "json", json.dumps(small), {"timestamp_field": "timestamp"}).events[0].raw_record
    assert raw == {"timestamp": "2026-01-02T03:04:05Z", "ab": "v"}


TXT = (
    "2026-01-02T03:04:05Z service started\n"
    "    at com.example.Stack.trace(Foo.java:12)\n"
    "\n"
    "2026-01-02 03:05:06+05:30 service stopped\r\n"
    "no timestamp here\n"
)


def test_text_lines_become_events_and_unmatched_lines_are_counted(tmp_path):
    r = run(tmp_path, "txt", TXT, {"timestamp_field": "iso8601"})
    assert [e.source_locator["line"] for e in r.events] == [1, 4]
    assert r.events[0].parsed.utc == utc(2026, 1, 2, 3, 4, 5)
    assert r.events[1].parsed.utc == utc(2026, 1, 1, 21, 35, 6)  # +05:30 offset applied
    assert r.events[0].title == "2026-01-02T03:04:05Z service started"
    assert r.events[0].raw_record == {"line": "2026-01-02T03:04:05Z service started"}
    assert r.lines_without_timestamp == 2 and any("2 non-empty line" in w for w in r.warnings)


def test_text_syslog_epoch_and_slash_patterns(tmp_path):
    sys_text = "Jan  5 03:04:05 host sshd[1]: hello\nJan  5 03:04:06 host sshd[1]: bye\n"
    r = run(tmp_path, "txt", sys_text, {"timestamp_field": "syslog_no_year"})
    assert [e.parsed.status for e in r.events] == ["ambiguous", "ambiguous"]
    r = run(tmp_path, "txt", sys_text, {"timestamp_field": "syslog_no_year", "assume_year": 2026, "timezone": "UTC"})
    assert r.events[0].parsed.utc == utc(2026, 1, 5, 3, 4, 5) and r.events[0].parsed.tz_basis == "configured"
    r = run(tmp_path, "txt", "1767323045 something\n", {"timestamp_field": "epoch_seconds_prefix"})
    assert r.events[0].parsed.utc == datetime.fromtimestamp(1767323045, UTC)
    r = run(tmp_path, "txt", "on 31/12/2026, 23:59:59 the end\n", {"timestamp_field": "slash_date_time"})
    assert r.events[0].parsed.utc == utc(2026, 12, 31, 23, 59, 59)
    with pytest.raises(ExtractionError) as exc:
        run(tmp_path, "txt", "x\n", {"timestamp_field": "nope"})
    assert exc.value.code == "MAPPING_FIELD_MISSING"


def test_dst_overlap_notes_are_counted(tmp_path):
    r = run(tmp_path, "txt", "2026-11-01 01:30:00 evt\n2026-07-01 01:30:00 evt\n",
            {"timestamp_field": "iso8601", "timezone": "America/New_York"})
    assert r.dst_notes == 1 and any("daylight-saving" in w for w in r.warnings)


def test_event_cap_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(extract_module, "MAX_EVENTS", 3)
    rows = "ts\n" + "\n".join(f"2026-01-02T03:04:{i:02d}Z" for i in range(10)) + "\n"
    r = run(tmp_path, "csv", rows, {"timestamp_field": "ts"})
    assert len(r.events) == 3 and r.truncated and any("stopped after" in w for w in r.warnings)


def test_invalid_mappings_and_unsupported_types(tmp_path):
    with pytest.raises(ExtractionError) as exc:
        run(tmp_path, "csv", "ts\n1\n", {"timestamp_field": "ts", "timezone": "Mars/Olympus"})
    assert exc.value.code == "INVALID_MAPPING"
    with pytest.raises(ExtractionError) as exc:
        run(tmp_path, "csv", "ts\n1\n", {})
    assert exc.value.code == "INVALID_MAPPING"
    with pytest.raises(ExtractionError) as exc:
        extract_events(tmp_path / "blob", detected_type="pdf", filename="a.pdf", evidence_id=EVID,
                       label="EV-1", mapping={"timestamp_field": "x"}, config={})
    assert exc.value.code == "UNSUPPORTED_TYPE"