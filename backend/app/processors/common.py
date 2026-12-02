"""Shared types and helpers for evidence processors. Standard library only.

Processors are pure: they read a file and return a ProcessingResult. They never touch the
database or the storage layer; the processing service persists what they return.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

MAX_INDEX_CHARS = 5 * 1024 * 1024  # text kept for search per evidence item
CHUNK_TARGET_CHARS = 2000
MAX_CELL_CHARS = 500
MAX_RECORD_CHARS = 1000
MAX_STRING_VALUE_CHARS = 2000

_SURROGATES = re.compile("[\ud800-\udfff]")


@dataclass
class MetaItem:
    namespace: str
    key: str
    presence: str = "present"  # present | absent | unsupported
    value: Any = None  # absent rows may carry {"reason": "..."}


@dataclass
class Chunk:
    locator: dict[str, Any]
    content: str


@dataclass
class DerivedFile:
    name: str
    data: bytes
    mime: str


@dataclass
class ProcessingResult:
    metadata: list[MetaItem] = field(default_factory=list)
    chunks: list[Chunk] = field(default_factory=list)
    derived: list[DerivedFile] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProcessorContext:
    filename: str
    detected_type: str
    size_bytes: int
    sha256: str
    config: dict[str, Any]


class ProcessingError(Exception):
    """`unsupported=True` marks files we cannot handle (rather than damaged ones)."""

    def __init__(self, code: str, message: str, *, unsupported: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.unsupported = unsupported


class Processor(Protocol):
    name: str
    version: str

    def process(self, path: Path, ctx: ProcessorContext) -> ProcessingResult: ...


def present(namespace: str, key: str, value: Any) -> MetaItem:
    return MetaItem(namespace, key, "present", json_safe(value))


def absent(namespace: str, key: str, reason: str | None = None) -> MetaItem:
    return MetaItem(namespace, key, "absent", {"reason": reason} if reason else None)


def clean_text(value: str) -> str:
    """Postgres text/JSONB cannot hold NUL, and psycopg cannot encode lone surrogates."""
    return _SURROGATES.sub("\ufffd", value.replace("\x00", ""))


def json_safe(value: Any, _depth: int = 0) -> Any:
    """Convert arbitrary extracted values into something JSONB accepts and that stays
    deterministic. Never raises."""
    if _depth > 20:
        return "<nested too deeply>"
    if value is None or isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        text = clean_text(value)
        return text if len(text) <= MAX_STRING_VALUE_CHARS else text[:MAX_STRING_VALUE_CHARS] + "…"
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        return raw.hex() if len(raw) <= 64 else {"binary_bytes": len(raw)}
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {clean_text(str(k)): json_safe(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        return [json_safe(v, _depth + 1) for v in items[:200]]
    if hasattr(value, "numerator") and hasattr(value, "denominator"):  # e.g. Pillow IFDRational
        try:
            return json_safe(float(value), _depth + 1)
        except (ZeroDivisionError, ValueError, OverflowError):
            return str(value)
    return json_safe(str(value), _depth + 1)


class ChunkBuilder:
    """Collects retrieval chunks under a total character budget."""

    def __init__(self, max_chars: int = MAX_INDEX_CHARS) -> None:
        self.max_chars = max_chars
        self.chunks: list[Chunk] = []
        self.chars = 0
        self.truncated = False

    def add(self, locator: dict[str, Any], content: str) -> bool:
        if self.truncated:
            return False
        content = clean_text(content).strip("\n")
        if not content.strip():
            return True
        if self.chars + len(content) > self.max_chars:
            self.truncated = True
            return False
        self.chunks.append(Chunk(locator, content))
        self.chars += len(content)
        return True

    def finish(self, result: ProcessingResult, namespace: str) -> None:
        result.chunks = self.chunks
        result.metadata.append(present(namespace, "indexed_chars", self.chars))
        result.metadata.append(present(namespace, "index_truncated", self.truncated))
        if self.truncated:
            result.warnings.append(
                f"Only the first {self.chars:,} characters were indexed for search "
                f"(limit {self.max_chars:,}); the rest of the file is preserved but not searchable."
            )


_PDF_DATE = re.compile(
    r"^D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(?:(Z|z)|([+-])(\d{2})(?:'?(\d{2})'?)?)?$"
)


def parse_pdf_date(raw: str | None) -> dict[str, Any] | None:
    """Parse a PDF date string (D:YYYYMMDDHHmmSSOHH'mm'). Returns None when it is not a
    valid PDF date. The instant is only absolute when the string carried an offset."""
    if not raw:
        return None
    match = _PDF_DATE.match(raw.strip())
    if not match:
        return None
    year, month, day, hour, minute, second, z, sign, off_h, off_m = match.groups()
    try:
        naive = datetime(
            int(year), int(month or 1), int(day or 1), int(hour or 0), int(minute or 0),
            int(second or 0),
        )
        if z:
            dt = naive.replace(tzinfo=timezone.utc)
            basis = "explicit_offset"
        elif sign:
            delta = timedelta(hours=int(off_h), minutes=int(off_m or 0))
            dt = naive.replace(tzinfo=timezone(delta if sign == "+" else -delta))
            basis = "explicit_offset"
        else:
            dt, basis = naive, "none"
    except ValueError:
        return None
    return {"raw": raw, "iso": dt.isoformat(), "tz_basis": basis}