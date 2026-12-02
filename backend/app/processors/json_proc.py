from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from app.processors.common import (
    MAX_RECORD_CHARS, ChunkBuilder, ProcessingError, ProcessingResult, ProcessorContext,
    clean_text, present,
)
from app.processors.timestamp_sniff import summarize_timestamp_values

_RECORDS_PER_CHUNK = 10
_SAMPLE_RECORDS = 1000
_MAX_DEPTH_SCAN = 200


def _max_depth(root: Any) -> int:
    best = 0
    stack: list[tuple[Any, int]] = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        best = max(best, depth)
        if best >= _MAX_DEPTH_SCAN:
            return best
        if isinstance(node, dict):
            stack.extend((v, depth + 1) for v in node.values() if isinstance(v, (dict, list)))
        elif isinstance(node, list):
            stack.extend((v, depth + 1) for v in node if isinstance(v, (dict, list)))
    return best


def _flat_fields(record: dict[str, Any]):
    """Direct keys plus one level of 'parent.child' for nested objects."""
    for key, value in record.items():
        if isinstance(value, dict):
            for sub_key, sub_value in value.items():
                if not isinstance(sub_value, (dict, list)):
                    yield f"{key}.{sub_key}", sub_value
        elif not isinstance(value, list):
            yield key, value


def _compact(value: Any) -> str:
    return clean_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str))[:MAX_RECORD_CHARS]


class JsonProcessor:
    name = "json"
    version = "1"

    def process(self, path: Path, ctx: ProcessorContext) -> ProcessingResult:
        result = ProcessingResult()
        builder = ChunkBuilder()
        ns = "json"
        is_jsonl = ctx.filename.lower().endswith(".jsonl")

        try:
            text = path.read_bytes().decode("utf-8-sig")
            if is_jsonl:
                data: Any = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                data = json.loads(text)
        except UnicodeDecodeError:
            raise ProcessingError("CORRUPT_FILE", "The file is not valid UTF-8 text")
        except json.JSONDecodeError as exc:
            raise ProcessingError(
                "CORRUPT_FILE", f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            )
        except RecursionError:
            raise ProcessingError("CORRUPT_FILE", "JSON is nested too deeply to process safely")

        root_type = "jsonl" if is_jsonl else type(data).__name__
        records: list[Any] | None = None
        record_pointer = ""  # simplified pointer: "/" + a top-level key
        candidates_paths: list[dict[str, Any]] = []

        if isinstance(data, list):
            records = data
        elif isinstance(data, dict):
            for key, value in data.items():
                if isinstance(value, list) and value and any(isinstance(v, dict) for v in value):
                    candidates_paths.append({"pointer": f"/{key}", "count": len(value)})
            if candidates_paths:
                best = max(candidates_paths, key=lambda c: c["count"])
                record_pointer = best["pointer"]
                records = data[record_pointer[1:]]

        # --- structure summary ---
        type_counts: Counter[str] = Counter()
        key_counts: Counter[str] = Counter()
        field_values: dict[str, list[Any]] = {}
        if records is not None:
            for rec in records[:_SAMPLE_RECORDS]:
                type_counts[type(rec).__name__] += 1
                if isinstance(rec, dict):
                    key_counts.update(rec.keys())
                    for fname, fvalue in _flat_fields(rec):
                        field_values.setdefault(fname, []).append(fvalue)

        ts_candidates = []
        for fname, values in list(field_values.items())[:500]:
            summary = summarize_timestamp_values(values)
            if summary:
                ts_candidates.append({"field": fname, **summary})

        # --- chunks ---
        if records is not None:
            for start in range(0, len(records), _RECORDS_PER_CHUNK):
                group = records[start : start + _RECORDS_PER_CHUNK]
                locator: dict[str, Any] = {"records": [start, start + len(group) - 1]}
                if record_pointer:
                    locator["pointer"] = record_pointer
                if not builder.add(locator, "\n".join(_compact(r) for r in group)):
                    break
            if isinstance(data, dict):
                for key, value in data.items():
                    if f"/{key}" != record_pointer:
                        builder.add({"pointer": f"/{key}"}, f"{key}: {_compact(value)}")
        elif isinstance(data, dict):
            for key, value in data.items():
                if not builder.add({"pointer": f"/{key}"}, f"{key}: {_compact(value)}"):
                    break
        else:
            builder.add({"pointer": ""}, _compact(data))

        result.metadata += [
            present(ns, "format", "jsonl" if is_jsonl else "json"),
            present(ns, "root_type", root_type),
            present(ns, "max_depth", _max_depth(data)),
        ]
        if isinstance(data, dict):
            result.metadata.append(present(ns, "top_level_keys", list(data.keys())[:100]))
        if records is not None:
            result.metadata += [
                present(ns, "record_count", len(records)),
                present(ns, "record_types", dict(type_counts)),
                present(ns, "record_keys", [{"key": k, "count": c} for k, c in key_counts.most_common(50)]),
            ]
        result.metadata += [
            present(ns, "record_path_candidates", candidates_paths),
            present(ns, "record_path_used", record_pointer or None),
            present(ns, "timestamp_candidates", ts_candidates),
        ]
        builder.finish(result, ns)
        result.summary = {"records": len(records) if records is not None else None, "chunks": len(result.chunks)}
        return result