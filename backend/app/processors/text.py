from __future__ import annotations

import re
from pathlib import Path

from app.processors.common import (
    CHUNK_TARGET_CHARS, ChunkBuilder, ProcessingError, ProcessingResult, ProcessorContext,
    present,
)

_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("iso8601", re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")),
    ("syslog_no_year", re.compile(rf"^(?:{_MONTHS})\s+\d{{1,2}}\s\d{{2}}:\d{{2}}:\d{{2}}", re.I)),
    ("slash_date_time", re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}[ ,T]+\d{1,2}:\d{2}")),
    ("epoch_seconds_prefix", re.compile(r"^\d{10}(?:\.\d+)?\b")),
]
_MAX_PIECE = 4000


def _pieces(line: str):
    if len(line) <= _MAX_PIECE:
        yield line
        return
    for i in range(0, len(line), _MAX_PIECE):
        yield line[i : i + _MAX_PIECE]


class TextProcessor:
    name = "text"
    version = "1"

    def process(self, path: Path, ctx: ProcessorContext) -> ProcessingResult:
        result = ProcessingResult()
        builder = ChunkBuilder()
        ns = "text"

        with path.open("rb") as raw:
            has_bom = raw.read(3) == b"\xef\xbb\xbf"

        line_count = 0
        char_count = 0
        crlf = lf = cr = 0
        pattern_hits = {name: {"lines": 0, "examples": []} for name, _ in _PATTERNS}

        buf: list[str] = []
        buf_chars = 0
        buf_start = 1

        def flush(end_line: int) -> None:
            nonlocal buf, buf_chars, buf_start
            if buf:
                builder.add({"lines": [buf_start, end_line]}, "".join(buf))
            buf, buf_chars, buf_start = [], 0, end_line + 1

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                for line in f:
                    line_count += 1
                    char_count += len(line)
                    if line.endswith("\r\n"):
                        crlf += 1
                    elif line.endswith("\n"):
                        lf += 1
                    elif line.endswith("\r"):
                        cr += 1
                    stripped = line.rstrip("\r\n")
                    for pname, pattern in _PATTERNS:
                        if pattern.search(stripped):
                            hit = pattern_hits[pname]
                            hit["lines"] += 1
                            if len(hit["examples"]) < 3:
                                hit["examples"].append(line_count)
                    if not builder.truncated:
                        for piece in _pieces(line):
                            buf.append(piece)
                            buf_chars += len(piece)
                            if buf_chars >= CHUNK_TARGET_CHARS:
                                flush(line_count)
        except UnicodeDecodeError:
            raise ProcessingError("CORRUPT_FILE", "The file is not valid UTF-8 text")
        flush(line_count)

        endings = [n for n, c in (("crlf", crlf), ("lf", lf), ("cr", cr)) if c]
        if len(endings) > 1:
            line_endings = "mixed"
        else:
            line_endings = endings[0] if endings else "none"

        result.metadata += [
            present(ns, "line_count", line_count),
            present(ns, "char_count", char_count),
            present(ns, "line_endings", line_endings),
            present(ns, "has_bom", has_bom),
            present(
                ns, "timestamp_patterns",
                [
                    {"kind": n, "matching_lines": h["lines"], "example_lines": h["examples"]}
                    for n, h in pattern_hits.items()
                    if h["lines"] > 0
                ],
            ),
        ]
        builder.finish(result, ns)
        result.summary = {"lines": line_count, "chunks": len(result.chunks)}
        return result