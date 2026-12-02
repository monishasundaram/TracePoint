"""Heuristic *classification* of timestamp-looking values. Standard library only.

This only decides what a value looks like so the UI can suggest columns to the
investigator. It does not convert anything to UTC; conversion belongs to the timeline
engine, which will require an explicit date order and time zone when a value is ambiguous.
These are transparent pattern rules, not a learned model.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_TIME = r"\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d{1,9})?)?(?:\s?[AaPp][Mm])?"

_ISO = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d{1,9})?)?)?\s?(Z|[+-]\d{2}(?::?\d{2})?)?$"
)
_EPOCH_S = re.compile(r"^\d{9,10}(?:\.\d{1,6})?$")
_EPOCH_MS = re.compile(r"^\d{12,13}$")
_SLASH = re.compile(rf"^(\d{{1,2}})[/.-](\d{{1,2}})[/.-](\d{{4}}|\d{{2}})(?:[ T]{_TIME})?$")
_YMD_SLASH = re.compile(rf"^(\d{{4}})[/.](\d{{1,2}})[/.](\d{{1,2}})(?:[ T]{_TIME})?$")
_TEXTUAL_DMY = re.compile(rf"^\d{{1,2}}[ -](?:{_MONTHS})[a-z]*[ ,-]*\d{{4}}(?:[ ,T]+{_TIME})?(?:\s?(?:Z|UTC|GMT|[+-]\d{{2}}:?\d{{2}}))?$", re.I)
_TEXTUAL_MDY = re.compile(rf"^(?:{_MONTHS})[a-z]*\.? \d{{1,2}},? \d{{4}}(?:[ ,T]+{_TIME})?(?:\s?(?:Z|UTC|GMT|[+-]\d{{2}}:?\d{{2}}))?$", re.I)
_SYSLOG = re.compile(rf"^(?:{_MONTHS})\s+\d{{1,2}}\s\d{{2}}:\d{{2}}:\d{{2}}$", re.I)
_TZ_SUFFIX = re.compile(r"(?:Z|UTC|GMT|[+-]\d{2}:?\d{2})$", re.I)

_EPOCH_MIN = 946_684_800  # 2000-01-01
_EPOCH_MAX = 4_102_444_800  # 2100-01-01


@dataclass(frozen=True)
class TimestampClass:
    kind: str
    has_timezone: bool
    ambiguous: bool


def classify_timestamp(value: Any) -> TimestampClass | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
    elif isinstance(value, str):
        text = value.strip()
    else:
        return None
    if not text or len(text) > 64:
        return None

    m = _ISO.match(text)
    if m:
        y, mo, d, tz = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        if 1 <= mo <= 12 and 1 <= d <= 31 and 1 <= y <= 9999:
            return TimestampClass("iso8601", tz is not None, False)
        return None

    if _EPOCH_S.match(text):
        return TimestampClass("epoch_seconds", True, False) if _EPOCH_MIN <= float(text) <= _EPOCH_MAX else None
    if _EPOCH_MS.match(text):
        return TimestampClass("epoch_millis", True, False) if _EPOCH_MIN * 1000 <= int(text) <= _EPOCH_MAX * 1000 else None

    m = _YMD_SLASH.match(text)
    if m:
        mo, d = int(m.group(2)), int(m.group(3))
        return TimestampClass("ymd_slash", False, False) if 1 <= mo <= 12 and 1 <= d <= 31 else None

    m = _SLASH.match(text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a > 31 or b > 31 or a == 0 or b == 0:
            return None
        if a > 12 and b <= 12:
            return TimestampClass("slash_date_dmy", False, False)
        if b > 12 and a <= 12:
            return TimestampClass("slash_date_mdy", False, False)
        if a > 12 and b > 12:
            return None
        return TimestampClass("slash_date", False, a != b)  # day/month order cannot be known

    if _TEXTUAL_DMY.match(text) or _TEXTUAL_MDY.match(text):
        return TimestampClass("textual_date", bool(_TZ_SUFFIX.search(text)), False)

    if _SYSLOG.match(text):
        return TimestampClass("syslog_no_year", False, True)  # the year is not recorded

    return None


def summarize_timestamp_values(
    values: Iterable[Any], *, min_confidence: float = 0.8, max_values: int = 200
) -> dict[str, Any] | None:
    """Decide whether a sample of values looks like a timestamp column. Returns None if not."""
    sampled = 0
    kinds: Counter[str] = Counter()
    tz_flags: dict[str, list[bool]] = {}
    ambiguous: dict[str, bool] = {}
    first_example: dict[str, str] = {}
    for raw in values:
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        sampled += 1
        cls = classify_timestamp(raw)
        if cls is not None:
            kinds[cls.kind] += 1
            tz_flags.setdefault(cls.kind, []).append(cls.has_timezone)
            ambiguous[cls.kind] = ambiguous.get(cls.kind, False) or cls.ambiguous
            first_example.setdefault(cls.kind, str(raw)[:64])
        if sampled >= max_values:
            break
    if sampled == 0 or not kinds:
        return None
    kind, count = kinds.most_common(1)[0]
    confidence = count / sampled
    if confidence < min_confidence:
        return None
    flags = tz_flags[kind]
    tz_info = "explicit" if all(flags) else ("none" if not any(flags) else "mixed")
    return {
        "kind": kind,
        "confidence": round(confidence, 2),
        "timezone_info": tz_info,
        "ambiguous": ambiguous[kind],
        "sample": first_example[kind],
        "values_sampled": sampled,
    }