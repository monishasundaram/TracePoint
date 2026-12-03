"""Event extraction from CSV, JSON/JSONL and text evidence using the investigator's mapping.

Pure: reads one file and returns events; it never touches the database. Every event keeps
its source locator, the untouched original record, and the original timestamp text. Records
whose timestamps cannot be resolved are still returned (status ambiguous/invalid/missing) so
nothing is silently dropped; they simply have no UTC time.

Event identity is the record's *position* (evidence + locator), not its timestamp, so changing
the mapping (for example the time zone) updates the same events instead of duplicating them.
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.processors.common import clean_text
from app.processors.csv_proc import sniff_dialect, unique_names
from app.timeline_engine.timestamps import ParsedTimestamp, TimeConfig, parse_timestamp
from app.utils.hashing import sha256_hex

MAX_EVENTS = 50_000
MAX_TITLE_CHARS = 200
MAX_DESCRIPTION_CHARS = 2000
MAX_CELL_CHARS = 4000
MAX_RAW_JSON_CHARS = 20_000

_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
TEXT_PATTERNS: dict[str, re.Pattern[str]] = {
    "iso8601": re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\s?(?:Z|[+-]\d{2}:?\d{2})?"),
    "syslog_no_year": re.compile(rf"^(?:{_MONTHS})\s+\d{{1,2}}\s\d{{2}}:\d{{2}}:\d{{2}}", re.I),
    "slash_date_time": re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}[ ,T]+\d{1,2}:\d{2}(?::\d{2})?(?:\s?[AaPp][Mm])?"),
    "epoch_seconds_prefix": re.compile(r"^\d{10}(?:\.\d+)?\b"),
}


class ExtractionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ExtractedEvent:
    parsed: ParsedTimestamp
    title: str
    description: str
    source_locator: dict[str, Any]
    raw_record: Any
    dedupe_key: str


@dataclass
class ExtractionResult:
    events: list[ExtractedEvent] = field(default_factory=list)
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)
    status_counts: dict[str, int] = field(default_factory=dict)
    dst_notes: int = 0
    lines_without_timestamp: int = 0


def dedupe_key(evidence_id: str, locator: dict[str, Any]) -> str:
    canonical = json.dumps(locator, sort_keys=True, separators=(",", ":"))
    return sha256_hex(f"{evidence_id}|{canonical}".encode("utf-8"))


def _cap(value: str, limit: int) -> str:
    value = clean_text(value)
    return value if len(value) <= limit else value[:limit] + "…[truncated]"


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return clean_text(value).strip()
    if isinstance(value, (bool, int, float)):
        return str(value)
    return clean_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str))


def _describe(pairs: list[tuple[str, str]]) -> str:
    lines = [f"{name}: {text}" for name, text in pairs if text]
    return _cap("\n".join(lines), MAX_DESCRIPTION_CHARS)


def _finish(result: ExtractionResult) -> ExtractionResult:
    counts = Counter(e.parsed.status for e in result.events)
    result.status_counts = {k: counts.get(k, 0) for k in ("parsed", "missing", "ambiguous", "invalid")}
    result.dst_notes = sum(1 for e in result.events if e.parsed.note and e.parsed.note.startswith("dst_"))
    if counts["ambiguous"]:
        result.warnings.append(
            f"{counts['ambiguous']} record(s) have ambiguous timestamps and were kept without a time. "
            "Set date_order / assume_year in the mapping and extract again."
        )
    if counts["invalid"]:
        result.warnings.append(f"{counts['invalid']} record(s) have invalid timestamps and were kept without a time.")
    if counts["missing"]:
        result.warnings.append(f"{counts['missing']} record(s) have no timestamp value and were kept without a time.")
    if result.dst_notes:
        result.warnings.append(
            f"{result.dst_notes} record(s) fall in a daylight-saving overlap; the first occurrence was assumed."
        )
    if result.truncated:
        result.warnings.append(
            f"Extraction stopped after {MAX_EVENTS:,} records; later records were not extracted."
        )
    return result


def extract_events(
    path: Path, *, detected_type: str, filename: str, evidence_id: str, label: str,
    mapping: dict[str, Any], config: dict[str, Any],
) -> ExtractionResult:
    """`label` is the display id (EV-0003); `config` is the evidence's processing_config."""
    try:
        time_cfg = TimeConfig.from_mapping(mapping)
    except ValueError as exc:
        raise ExtractionError("INVALID_MAPPING", str(exc))
    if not mapping.get("timestamp_field"):
        raise ExtractionError("INVALID_MAPPING", "The mapping has no timestamp_field")
    if detected_type == "csv":
        return _finish(_extract_csv(path, label, evidence_id, mapping, config, time_cfg))
    if detected_type == "json":
        return _finish(_extract_json(path, filename, label, evidence_id, mapping, time_cfg))
    if detected_type == "txt":
        return _finish(_extract_text(path, evidence_id, mapping, time_cfg))
    raise ExtractionError("UNSUPPORTED_TYPE", f"Events cannot be extracted from {detected_type} evidence")


# ----------------------------------------------------------------------- CSV
def _extract_csv(path, label, evidence_id, mapping, config, time_cfg) -> ExtractionResult:
    result = ExtractionResult()
    has_header = bool(config.get("has_header", True))
    ts_field = mapping["timestamp_field"]
    title_field = mapping.get("title_field")
    desc_fields = list(mapping.get("description_fields") or [])
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            sample = f.read(64 * 1024)
            f.seek(0)
            reader = csv.reader(f, sniff_dialect(sample))
            names: list[str] = []
            index: dict[str, int] = {}
            header_pending = True
            row_no = 0
            for cells in reader:
                if not any(c.strip() for c in cells):
                    continue
                if header_pending:
                    header_pending = False
                    names = unique_names(cells) if has_header else [f"col_{i}" for i in range(1, len(cells) + 1)]
                    index = {n: i for i, n in enumerate(names)}
                    for needed in [ts_field, title_field, *desc_fields]:
                        if needed is not None and needed not in index:
                            raise ExtractionError(
                                "MAPPING_FIELD_MISSING",
                                f"Column '{needed}' was not found. Columns: {names[:30]}",
                            )
                    if has_header:
                        continue
                row_no += 1
                if len(result.events) >= MAX_EVENTS:
                    result.truncated = True
                    break

                def cell(name: str | None) -> str | None:
                    if name is None:
                        return None
                    i = index[name]
                    return cells[i] if i < len(cells) else None

                locator = {"row": row_no}
                title = _as_text(cell(title_field)) if title_field else ""
                raw = {
                    (names[i] if i < len(names) else f"col_{i + 1}"): _cap(c, MAX_CELL_CHARS)
                    for i, c in enumerate(cells)
                }
                result.events.append(ExtractedEvent(
                    parsed=parse_timestamp(cell(ts_field), time_cfg),
                    title=_cap(title or f"{label} row {row_no}", MAX_TITLE_CHARS),
                    description=_describe([(n, _as_text(cell(n))) for n in desc_fields]),
                    source_locator=locator, raw_record=raw,
                    dedupe_key=dedupe_key(evidence_id, locator),
                ))
    except csv.Error as exc:
        raise ExtractionError("CORRUPT_FILE", f"CSV parse error: {exc}")
    except UnicodeDecodeError:
        raise ExtractionError("CORRUPT_FILE", "The file is not valid UTF-8 text")
    if header_pending:
        raise ExtractionError("CORRUPT_FILE", "The CSV file contains no rows")
    return result


# ---------------------------------------------------------------------- JSON
def _field_value(record: Any, name: str) -> Any:
    if not isinstance(record, dict):
        return None
    if name in record:
        return record[name]
    if "." in name:
        parent, child = name.split(".", 1)
        sub = record.get(parent)
        if isinstance(sub, dict):
            return sub.get(child)
    return None


def _largest_record_list(data: dict[str, Any]) -> tuple[str, list[Any]] | None:
    best: tuple[str, list[Any]] | None = None
    for key, value in data.items():
        if isinstance(value, list) and value and any(isinstance(v, dict) for v in value):
            if best is None or len(value) > len(best[1]):
                best = (key, value)
    return best


def _extract_json(path, filename, label, evidence_id, mapping, time_cfg) -> ExtractionResult:
    result = ExtractionResult()
    is_jsonl = filename.lower().endswith(".jsonl")
    try:
        text = path.read_bytes().decode("utf-8-sig")
        data: Any = [json.loads(l) for l in text.splitlines() if l.strip()] if is_jsonl else json.loads(text)
    except UnicodeDecodeError:
        raise ExtractionError("CORRUPT_FILE", "The file is not valid UTF-8 text")
    except json.JSONDecodeError as exc:
        raise ExtractionError("CORRUPT_FILE", f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}")
    except RecursionError:
        raise ExtractionError("CORRUPT_FILE", "JSON is nested too deeply to process safely")

    pointer = mapping.get("record_path")
    pointer_used: str | None = None
    if isinstance(data, list):
        if pointer is not None and not is_jsonl:
            raise ExtractionError("MAPPING_FIELD_MISSING", "record_path was given but the records are at the top level")
        records = data
    elif isinstance(data, dict):
        if pointer:
            records = data.get(pointer[1:])
            if not isinstance(records, list):
                raise ExtractionError("MAPPING_FIELD_MISSING", f"record_path {pointer!r} is not a list of records")
            pointer_used = pointer
        else:
            found = _largest_record_list(data)
            if found is None:
                raise ExtractionError("NO_RECORDS", "No list of records was found in this JSON document")
            pointer_used, records = f"/{found[0]}", found[1]
    else:
        raise ExtractionError("NO_RECORDS", "This JSON document is a single value, not a set of records")

    ts_field = mapping["timestamp_field"]
    title_field = mapping.get("title_field")
    desc_fields = list(mapping.get("description_fields") or [])
    for index, record in enumerate(records):
        if len(result.events) >= MAX_EVENTS:
            result.truncated = True
            break
        locator: dict[str, Any] = {"record": index}
        if pointer_used:
            locator["pointer"] = pointer_used
        title = _as_text(_field_value(record, title_field)) if title_field else ""
        raw: Any = record
        if len(json.dumps(record, default=str)) > MAX_RAW_JSON_CHARS:
            raw = {"truncated": True, "preview": _cap(json.dumps(record, ensure_ascii=False, default=str), 2000)}
        result.events.append(ExtractedEvent(
            parsed=parse_timestamp(_field_value(record, ts_field), time_cfg),
            title=_cap(title or f"{label} record {index}", MAX_TITLE_CHARS),
            description=_describe([(n, _as_text(_field_value(record, n))) for n in desc_fields]),
            source_locator=locator, raw_record=_sanitize(raw),
            dedupe_key=dedupe_key(evidence_id, locator),
        ))
    return result


def _sanitize(value: Any) -> Any:
    """Make a JSON value safe for JSONB (no NUL characters in strings or keys)."""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, dict):
        return {clean_text(str(k)): _sanitize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize(v) for v in value]
    if isinstance(value, float) and value != value:
        return None
    return value


# ---------------------------------------------------------------------- text
def _extract_text(path, evidence_id, mapping, time_cfg) -> ExtractionResult:
    result = ExtractionResult()
    kind = mapping["timestamp_field"]
    pattern = TEXT_PATTERNS.get(kind)
    if pattern is None:
        raise ExtractionError(
            "MAPPING_FIELD_MISSING", f"Unknown text timestamp pattern '{kind}'. Known: {sorted(TEXT_PATTERNS)}"
        )
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            for line_no, line in enumerate(f, start=1):
                stripped = line.rstrip("\r\n")
                match = pattern.search(stripped)
                if match is None:
                    if stripped.strip():
                        result.lines_without_timestamp += 1
                    continue
                if len(result.events) >= MAX_EVENTS:
                    result.truncated = True
                    break
                token = match.group(0).strip()
                if kind == "slash_date_time":
                    token = re.sub(r"[ ,T]+", " ", token, count=1)
                locator = {"line": line_no}
                result.events.append(ExtractedEvent(
                    parsed=parse_timestamp(token, time_cfg),
                    title=_cap(stripped.strip() or f"line {line_no}", MAX_TITLE_CHARS),
                    description="", source_locator=locator,
                    raw_record={"line": _cap(stripped, MAX_CELL_CHARS)},
                    dedupe_key=dedupe_key(evidence_id, locator),
                ))
    except UnicodeDecodeError:
        raise ExtractionError("CORRUPT_FILE", "The file is not valid UTF-8 text")
    if result.lines_without_timestamp:
        result.warnings.append(
            f"{result.lines_without_timestamp} non-empty line(s) had no '{kind}' timestamp and were not "
            "extracted (for example continuation lines)."
        )
    return result