import json

import pytest

from app.processors.common import ProcessingError, ProcessorContext
from app.processors.csv_proc import CsvProcessor
from app.processors.json_proc import JsonProcessor
from app.processors.text import TextProcessor


def ctx(name, kind, config=None):
    return ProcessorContext(filename=name, detected_type=kind, size_bytes=1, sha256="0" * 64, config=config or {})


def meta(result):
    return {f"{m.namespace}.{m.key}": m.value for m in result.metadata}


def run(tmp_path, processor, name, kind, content, config=None):
    p = tmp_path / "blob"
    p.write_bytes(content)
    return processor.process(p, ctx(name, kind, config))


# ---------------------------------------------------------------- text
def test_text_basic_metadata_and_chunk_locators(tmp_path):
    lines = [f"2026-01-02T03:04:{i:02d}Z event number {i}" for i in range(60)]
    r = run(tmp_path, TextProcessor(), "log.txt", "txt", ("\n".join(lines) + "\n").encode())
    m = meta(r)
    assert m["text.line_count"] == 60 and m["text.line_endings"] == "lf" and m["text.has_bom"] is False
    patterns = {p["kind"]: p for p in m["text.timestamp_patterns"]}
    assert patterns["iso8601"]["matching_lines"] == 60 and patterns["iso8601"]["example_lines"] == [1, 2, 3]
    assert r.chunks[0].locator["lines"][0] == 1 and r.chunks[-1].locator["lines"][1] == 60
    assert "event number 59" in r.chunks[-1].content
    covered = [ln for c in r.chunks for ln in range(c.locator["lines"][0], c.locator["lines"][1] + 1)]
    assert covered == list(range(1, 61))  # every line is in exactly one chunk
    assert m["text.index_truncated"] is False


def test_text_line_endings_bom_and_no_timestamps(tmp_path):
    assert meta(run(tmp_path, TextProcessor(), "a.txt", "txt", b"a\r\nb\r\n"))["text.line_endings"] == "crlf"
    assert meta(run(tmp_path, TextProcessor(), "a.txt", "txt", b"a\nb\r\nc"))["text.line_endings"] == "mixed"
    assert meta(run(tmp_path, TextProcessor(), "a.txt", "txt", b"single line"))["text.line_endings"] == "none"
    m = meta(run(tmp_path, TextProcessor(), "a.txt", "txt", b"\xef\xbb\xbfhello world\n"))
    assert m["text.has_bom"] is True and m["text.timestamp_patterns"] == []


def test_text_very_long_line_is_split_without_losing_characters(tmp_path):
    r = run(tmp_path, TextProcessor(), "a.txt", "txt", b"x" * 10000)
    assert sum(len(c.content) for c in r.chunks) == 10000 and len(r.chunks) >= 3


def test_text_syslog_pattern(tmp_path):
    r = run(tmp_path, TextProcessor(), "syslog.txt", "txt", b"Jan  5 03:04:05 host sshd[1]: hi\nJan  5 03:04:06 host sshd[1]: ho\n")
    assert [p["kind"] for p in meta(r)["text.timestamp_patterns"]] == ["syslog_no_year"]


# ----------------------------------------------------------------- csv
CSV = (
    "ts,user,when,note\n"
    "2026-01-02T03:04:05Z,alice,1767323045,login ok\n"
    "2026-01-02T03:05:05Z,bob,1767323105,\"multi\nline note\"\n"
    "\n"
    "2026-01-02T03:06:05Z,carol,1767323165,logout\n"
)


def test_csv_structure_columns_and_timestamp_candidates(tmp_path):
    r = run(tmp_path, CsvProcessor(), "a.csv", "csv", CSV.encode())
    m = meta(r)
    assert m["csv.columns"] == ["ts", "user", "when", "note"]
    assert m["csv.row_count"] == 3 and m["csv.blank_rows"] == 1 and m["csv.ragged_rows"] == 0
    assert m["csv.delimiter"] == ","
    cands = {c["column"]: c for c in m["csv.timestamp_candidates"]}
    assert set(cands) == {"ts", "when"}
    assert cands["ts"]["kind"] == "iso8601" and cands["ts"]["timezone_info"] == "explicit"
    assert cands["when"]["kind"] == "epoch_seconds"
    assert r.chunks[0].locator == {"rows": [1, 3]}
    assert "user: bob" in r.chunks[0].content and "multi\nline note" in r.chunks[0].content


def test_csv_semicolon_and_tab_delimiters_detected(tmp_path):
    semi = "a;b;c\n1;2;3\n4;5;6\n7;8;9\n"
    assert meta(run(tmp_path, CsvProcessor(), "a.csv", "csv", semi.encode()))["csv.delimiter"] == ";"
    tab = "a\tb\tc\n1\t2\t3\n4\t5\t6\n"
    assert meta(run(tmp_path, CsvProcessor(), "a.csv", "csv", tab.encode()))["csv.delimiter"] == "\t"


def test_csv_header_names_are_made_unique_and_non_empty(tmp_path):
    r = run(tmp_path, CsvProcessor(), "a.csv", "csv", b"id,,id,id\n1,2,3,4\n")
    assert meta(r)["csv.columns"] == ["id", "col_2", "id_2", "id_3"]


def test_csv_without_header_config(tmp_path):
    r = run(tmp_path, CsvProcessor(), "a.csv", "csv", b"1,2\n3,4\n", config={"has_header": False})
    m = meta(r)
    assert m["csv.columns"] == ["col_1", "col_2"] and m["csv.row_count"] == 2


def test_csv_ragged_rows_reported_not_hidden(tmp_path):
    r = run(tmp_path, CsvProcessor(), "a.csv", "csv", b"a,b,c\n1,2,3\n1,2\n1,2,3,4\n")
    m = meta(r)
    assert m["csv.ragged_rows"] == 2 and m["csv.max_row_width"] == 4
    assert any("different number of fields" in w for w in r.warnings)


def test_csv_ambiguous_dates_are_flagged(tmp_path):
    r = run(tmp_path, CsvProcessor(), "a.csv", "csv", b"d,x\n03/04/2026,a\n05/06/2026,b\n")
    cand = meta(r)["csv.timestamp_candidates"][0]
    assert cand["ambiguous"] is True and cand["timezone_info"] == "none"


def test_csv_header_only_and_bom_and_large_field(tmp_path):
    assert meta(run(tmp_path, CsvProcessor(), "a.csv", "csv", b"a,b\n"))["csv.row_count"] == 0
    assert meta(run(tmp_path, CsvProcessor(), "a.csv", "csv", b"\xef\xbb\xbfa,b\n1,2\n"))["csv.columns"] == ["a", "b"]
    big = b"a,b\n" + b"x" * 300000 + b",1\n"
    r = run(tmp_path, CsvProcessor(), "a.csv", "csv", big)
    assert meta(r)["csv.row_count"] == 1
    assert max(len(c.content) for c in r.chunks) < 2000  # cells are truncated in the search index


def test_csv_truly_empty_content_is_an_error(tmp_path):
    with pytest.raises(ProcessingError) as exc:
        run(tmp_path, CsvProcessor(), "a.csv", "csv", b"\n\n")
    assert exc.value.code == "CORRUPT_FILE"


# ---------------------------------------------------------------- json
EVENTS = [
    {"timestamp": "2026-01-02T03:04:05Z", "user": "alice", "meta": {"time": 1767323045, "ip": "10.0.0.1"}},
    {"timestamp": "2026-01-02T03:05:05Z", "user": "bob", "meta": {"time": 1767323105, "ip": "10.0.0.2"}},
]


def test_json_array_of_records(tmp_path):
    r = run(tmp_path, JsonProcessor(), "e.json", "json", json.dumps(EVENTS).encode())
    m = meta(r)
    assert m["json.root_type"] == "list" and m["json.record_count"] == 2 and m["json.format"] == "json"
    assert {k["key"] for k in m["json.record_keys"]} == {"timestamp", "user", "meta"}
    cands = {c["field"]: c for c in m["json.timestamp_candidates"]}
    assert set(cands) == {"timestamp", "meta.time"}
    assert cands["timestamp"]["kind"] == "iso8601" and cands["meta.time"]["kind"] == "epoch_seconds"
    assert m["json.record_path_used"] is None and m["json.max_depth"] == 3
    assert r.chunks[0].locator == {"records": [0, 1]} and "alice" in r.chunks[0].content


def test_json_object_with_record_list_picks_the_largest_candidate(tmp_path):
    doc = {"version": 2, "small": [{"a": 1}], "events": EVENTS * 3, "tags": ["x", "y"]}
    r = run(tmp_path, JsonProcessor(), "e.json", "json", json.dumps(doc).encode())
    m = meta(r)
    assert m["json.record_path_used"] == "/events" and m["json.record_count"] == 6
    assert {c["pointer"] for c in m["json.record_path_candidates"]} == {"/small", "/events"}
    pointers = [c.locator.get("pointer") for c in r.chunks]
    assert "/events" in pointers and "/version" in pointers and "/tags" in pointers


def test_jsonl_records_and_blank_lines(tmp_path):
    content = (json.dumps(EVENTS[0]) + "\n\n" + json.dumps(EVENTS[1]) + "\n").encode()
    r = run(tmp_path, JsonProcessor(), "e.jsonl", "json", content)
    m = meta(r)
    assert m["json.format"] == "jsonl" and m["json.root_type"] == "jsonl" and m["json.record_count"] == 2


def test_json_scalar_and_plain_object_roots(tmp_path):
    r = run(tmp_path, JsonProcessor(), "n.json", "json", b"42")
    assert meta(r)["json.root_type"] == "int" and r.chunks[0].locator == {"pointer": ""}
    r = run(tmp_path, JsonProcessor(), "o.json", "json", b'{"a": "x", "b": {"c": 1}}')
    assert meta(r)["json.top_level_keys"] == ["a", "b"] and len(r.chunks) == 2


def test_json_invalid_content_is_a_clear_error(tmp_path):
    with pytest.raises(ProcessingError) as exc:
        run(tmp_path, JsonProcessor(), "bad.json", "json", b'{"a": ')
    assert exc.value.code == "CORRUPT_FILE" and "line 1" in exc.value.message


def test_json_keys_with_hostile_characters_are_stored_safely(tmp_path):
    doc = [{"a\u0000b": "v\u0000", "ok": "1"}]
    r = run(tmp_path, JsonProcessor(), "e.json", "json", json.dumps(doc).encode())
    assert all("\x00" not in c.content for c in r.chunks)
    assert all("\x00" not in json.dumps(m.value) for m in r.metadata)