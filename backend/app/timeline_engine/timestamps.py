"""Timestamp parsing and UTC normalisation. Standard library only.

Principles
- Nothing is guessed silently. A value that needs a decision the investigator has not made
  (day/month order, a missing year) is returned as status "ambiguous", never as a best guess.
- The original text and the way the time zone was determined are always preserved:
    explicit_offset  the value itself carried an offset / Z (epoch values are UTC by definition)
    configured       the investigator named the source time zone
    assumed_utc      naive value, no zone configured: UTC is assumed (and flagged)
- Local times that do not exist (DST gap) are "invalid". Local times that occur twice (DST
  overlap) are parsed as the first occurrence and carry a note, because discarding a whole
  hour of events would be worse than flagging it.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from app.utils.tz import is_valid_timezone

UTC = timezone.utc
YEAR_MIN, YEAR_MAX = 1900, 2200
_EPOCH0 = datetime(1970, 1, 1, tzinfo=UTC)
_EPOCH_MIN = 946_684_800  # 2000-01-01: bounds for *guessing* the epoch unit
_EPOCH_MAX = 4_102_444_800  # 2100-01-01
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]
_DATE_ORDERS = ("dmy", "mdy", "ymd")
_EPOCH_UNITS = ("s", "ms")

_TIME = r"(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,](\d{1,9}))?)?(?:\s?([AaPp][Mm]))?"
_TZ = r"(Z|z|UTC|GMT|[+-]\d{2}(?::?\d{2})?)"

_EPOCH = re.compile(r"^(\d{1,13})(?:\.(\d{1,9}))?$")
_ISO = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d{1,9}))?)?)?\s?(Z|z|[+-]\d{2}(?::?\d{2})?)?$"
)
_YMD_SLASH = re.compile(rf"^(\d{{4}})[/.](\d{{1,2}})[/.](\d{{1,2}})(?:[ T]{_TIME})?(?:\s?{_TZ})?$")
_SLASH = re.compile(rf"^(\d{{1,2}})[/.-](\d{{1,2}})[/.-](\d{{4}}|\d{{2}})(?:[ T]{_TIME})?(?:\s?{_TZ})?$")
_TEXT_DMY = re.compile(rf"^(\d{{1,2}})[ -]([A-Za-z]{{3,9}})\.?[ ,-]*(\d{{4}})(?:[ ,T]+{_TIME})?(?:\s?{_TZ})?$")
_TEXT_MDY = re.compile(rf"^([A-Za-z]{{3,9}})\.? (\d{{1,2}}),? (\d{{4}})(?:[ ,T]+{_TIME})?(?:\s?{_TZ})?$")
_SYSLOG = re.compile(r"^([A-Za-z]{3})\s+(\d{1,2})\s(\d{2}):(\d{2}):(\d{2})$")


@dataclass(frozen=True)
class TimeConfig:
    timezone: str | None = None  # 'UTC', IANA name or fixed offset: the source's zone for naive values
    date_order: str | None = None  # 'dmy' | 'mdy' | 'ymd': resolves ambiguous numeric dates
    epoch_unit: str | None = None  # 's' | 'ms': overrides unit guessing for all-digit values
    assume_year: int | None = None  # supplies the year for syslog-style values

    def __post_init__(self) -> None:
        if self.timezone is not None and not is_valid_timezone(self.timezone):
            raise ValueError(f"unknown time zone: {self.timezone!r}")
        if self.date_order is not None and self.date_order not in _DATE_ORDERS:
            raise ValueError(f"date_order must be one of {_DATE_ORDERS}")
        if self.epoch_unit is not None and self.epoch_unit not in _EPOCH_UNITS:
            raise ValueError(f"epoch_unit must be one of {_EPOCH_UNITS}")
        if self.assume_year is not None and not (YEAR_MIN <= self.assume_year <= YEAR_MAX):
            raise ValueError("assume_year is out of range")

    @classmethod
    def from_mapping(cls, mapping: dict[str, Any]) -> "TimeConfig":
        return cls(
            timezone=mapping.get("timezone"), date_order=mapping.get("date_order"),
            epoch_unit=mapping.get("epoch_unit"), assume_year=mapping.get("assume_year"),
        )


@dataclass(frozen=True)
class ParsedTimestamp:
    status: str  # parsed | missing | ambiguous | invalid   (matches the timestamp_status enum)
    utc: datetime | None
    original_text: str | None
    original_tz: str | None  # 'UTC', '+05:30', an IANA name; None when the zone is unknown
    tz_basis: str  # explicit_offset | configured | assumed_utc | none   (matches the tz_basis enum)
    precision: str  # day | minute | second | subsecond
    reason: str | None = None  # why a value is not parsed
    note: str | None = None  # a caveat on a parsed value (e.g. DST overlap)


DEFAULT_CONFIG = TimeConfig()


def _missing() -> ParsedTimestamp:
    return ParsedTimestamp("missing", None, None, None, "none", "second", "no value")


def _invalid(text: str | None, reason: str) -> ParsedTimestamp:
    return ParsedTimestamp("invalid", None, text, None, "none", "second", reason)


def _ambiguous(text: str | None, reason: str) -> ParsedTimestamp:
    return ParsedTimestamp("ambiguous", None, text, None, "none", "second", reason)


def _month_number(name: str) -> int | None:
    n = name.lower()
    if len(n) < 3:
        return None
    for index, full in enumerate(_MONTHS, start=1):
        if full.startswith(n):
            return index
    return None


def _tz_token(token: str) -> tuple[tzinfo, str]:
    """Explicit zone written in the value: Z/UTC/GMT or an offset. Raises ValueError."""
    if token.upper() in ("Z", "UTC", "GMT"):
        return UTC, "UTC"
    sign = 1 if token[0] == "+" else -1
    digits = token[1:].replace(":", "")
    if len(digits) == 2:
        hours, minutes = int(digits), 0
    elif len(digits) == 4:
        hours, minutes = int(digits[:2]), int(digits[2:])
    else:
        raise ValueError(f"unreadable UTC offset {token!r}")
    if minutes > 59 or hours * 60 + minutes > 14 * 60:
        raise ValueError(f"UTC offset {token!r} is out of range")
    label = f"{'+' if sign > 0 else '-'}{hours:02d}:{minutes:02d}"
    return timezone(sign * timedelta(hours=hours, minutes=minutes)), label


def _time_parts(hh, mm, ss, frac, ampm) -> tuple[int, int, int, int, str]:
    if hh is None:
        return 0, 0, 0, 0, "day"
    h, m = int(hh), int(mm)
    s = int(ss) if ss is not None else 0
    precision = "minute" if ss is None else ("subsecond" if frac else "second")
    micro = int(frac.ljust(6, "0")[:6]) if frac else 0
    if ampm:
        if not 1 <= h <= 12:
            raise ValueError("a 12-hour clock needs an hour from 1 to 12")
        h = h % 12 + (12 if ampm.lower() == "pm" else 0)
    if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= s <= 59):
        raise ValueError("time of day is out of range")
    return h, m, s, micro, precision


def _localize_configured(naive: datetime, name: str) -> tuple[datetime, str | None]:
    """Returns (utc, note). Raises ValueError for a local time that does not exist."""
    if name.upper() == "UTC":
        return naive.replace(tzinfo=UTC), None
    if name[0] in "+-":
        zone, _ = _tz_token(name)
        return naive.replace(tzinfo=zone).astimezone(UTC), None
    zone = ZoneInfo(name)
    first = naive.replace(tzinfo=zone, fold=0)
    second = naive.replace(tzinfo=zone, fold=1)
    utc_first = first.astimezone(UTC)
    if utc_first.astimezone(zone).replace(tzinfo=None) != naive:
        raise ValueError(f"{naive:%Y-%m-%d %H:%M:%S} does not exist in {name} (clocks skipped forward)")
    if second.astimezone(UTC) != utc_first:
        return utc_first, (
            f"dst_overlap: this local time occurs twice in {name}; the first occurrence was assumed"
        )
    return utc_first, None


def _build(
    text: str, y: int, mo: int, d: int, h: int, mi: int, s: int, micro: int, precision: str,
    explicit: tuple[tzinfo, str] | None, cfg: TimeConfig,
) -> ParsedTimestamp:
    if not YEAR_MIN <= y <= YEAR_MAX:
        return _invalid(text, f"year {y} is outside the supported range {YEAR_MIN}-{YEAR_MAX}")
    try:
        naive = datetime(y, mo, d, h, mi, s, micro)
    except ValueError:
        return _invalid(text, f"{y:04d}-{mo:02d}-{d:02d} is not a valid calendar date")
    if explicit is not None:
        zone, label = explicit
        return ParsedTimestamp("parsed", naive.replace(tzinfo=zone).astimezone(UTC), text, label,
                               "explicit_offset", precision)
    if cfg.timezone:
        try:
            utc, note = _localize_configured(naive, cfg.timezone)
        except ValueError as exc:
            return _invalid(text, str(exc))
        return ParsedTimestamp("parsed", utc, text, cfg.timezone, "configured", precision, note=note)
    return ParsedTimestamp("parsed", naive.replace(tzinfo=UTC), text, None, "assumed_utc", precision,
                           note="no time zone in the value or the configuration; UTC was assumed")


def _parse_epoch(text: str, match: re.Match[str], cfg: TimeConfig) -> ParsedTimestamp | None:
    int_part, frac = match.group(1), match.group(2)
    unit = cfg.epoch_unit
    if unit is None:
        if len(int_part) in (9, 10) and _EPOCH_MIN <= int(int_part) <= _EPOCH_MAX:
            unit = "s"
        elif len(int_part) in (12, 13) and _EPOCH_MIN * 1000 <= int(int_part) <= _EPOCH_MAX * 1000:
            unit = "ms"
        else:
            return None
    if unit == "s":
        seconds, micro = int(int_part), (int(frac.ljust(6, "0")[:6]) if frac else 0)
        precision = "subsecond" if frac else "second"
    else:
        total_ms = int(int_part)
        seconds = total_ms // 1000
        micro = (total_ms % 1000) * 1000 + (int(frac.ljust(3, "0")[:3]) if frac else 0)
        precision = "subsecond"
    when = _EPOCH0 + timedelta(seconds=seconds, microseconds=micro)
    if not YEAR_MIN <= when.year <= YEAR_MAX:
        return _invalid(text, f"epoch value is outside the supported years {YEAR_MIN}-{YEAR_MAX}")
    return ParsedTimestamp("parsed", when, text, "UTC", "explicit_offset", precision,
                           note="epoch values are UTC by definition")


def parse_timestamp(value: Any, cfg: TimeConfig = DEFAULT_CONFIG) -> ParsedTimestamp:
    if value is None:
        return _missing()
    if isinstance(value, bool):
        return _invalid(str(value), "a boolean is not a timestamp")
    if isinstance(value, float):
        if not math.isfinite(value):
            return _invalid(str(value), "not a finite number")
        text = repr(value)
        if "e" in text or "E" in text:
            text = format(value, ".6f").rstrip("0").rstrip(".")
    elif isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        return _invalid(None, f"a {type(value).__name__} value is not a timestamp")
    if not text:
        return _missing()
    if len(text) > 64:
        return _invalid(text[:64], "value is too long to be a timestamp")

    m = _EPOCH.match(text)
    if m:
        parsed = _parse_epoch(text, m, cfg)
        if parsed is not None:
            return parsed

    try:
        m = _ISO.match(text)
        if m:
            y, mo, d = int(m[1]), int(m[2]), int(m[3])
            h, mi, s, micro, precision = _time_parts(m[4], m[5], m[6], m[7], None)
            explicit = _tz_token(m[8]) if m[8] else None
            return _build(text, y, mo, d, h, mi, s, micro, precision, explicit, cfg)

        m = _YMD_SLASH.match(text)
        if m:
            h, mi, s, micro, precision = _time_parts(m[4], m[5], m[6], m[7], m[8])
            explicit = _tz_token(m[9]) if m[9] else None
            return _build(text, int(m[1]), int(m[2]), int(m[3]), h, mi, s, micro, precision, explicit, cfg)

        m = _SLASH.match(text)
        if m:
            a, b, year_text = int(m[1]), int(m[2]), m[3]
            if len(year_text) == 2:
                return _ambiguous(text, "two-digit years are not interpreted because the century cannot be known")
            if a == 0 or b == 0 or a > 31 or b > 31 or (a > 12 and b > 12):
                return _invalid(text, "not a valid day/month combination")
            order = cfg.date_order if cfg.date_order in ("dmy", "mdy") else None
            if a > 12:
                if order == "mdy":
                    return _invalid(text, f"day {a} conflicts with the configured month-first date order")
                day, month = a, b
            elif b > 12:
                if order == "dmy":
                    return _invalid(text, f"day {b} conflicts with the configured day-first date order")
                month, day = a, b
            elif a == b:
                day = month = a
            elif order is None:
                return _ambiguous(
                    text, f"{text.split()[0]} could be day/month or month/day; set date_order to resolve it"
                )
            elif order == "dmy":
                day, month = a, b
            else:
                month, day = a, b
            h, mi, s, micro, precision = _time_parts(m[4], m[5], m[6], m[7], m[8])
            explicit = _tz_token(m[9]) if m[9] else None
            return _build(text, int(year_text), month, day, h, mi, s, micro, precision, explicit, cfg)

        m = _TEXT_DMY.match(text)
        if m:
            month = _month_number(m[2])
            if month is None:
                return _invalid(text, f"unknown month name {m[2]!r}")
            h, mi, s, micro, precision = _time_parts(m[4], m[5], m[6], m[7], m[8])
            explicit = _tz_token(m[9]) if m[9] else None
            return _build(text, int(m[3]), month, int(m[1]), h, mi, s, micro, precision, explicit, cfg)

        m = _TEXT_MDY.match(text)
        if m:
            month = _month_number(m[1])
            if month is None:
                return _invalid(text, f"unknown month name {m[1]!r}")
            h, mi, s, micro, precision = _time_parts(m[4], m[5], m[6], m[7], m[8])
            explicit = _tz_token(m[9]) if m[9] else None
            return _build(text, int(m[3]), month, int(m[2]), h, mi, s, micro, precision, explicit, cfg)

        m = _SYSLOG.match(text)
        if m:
            month = _month_number(m[1])
            if month is None:
                return _invalid(text, f"unknown month name {m[1]!r}")
            if cfg.assume_year is None:
                return _ambiguous(text, "the value records no year; set assume_year to resolve it")
            h, mi, s, micro, precision = _time_parts(m[3], m[4], m[5], None, None)
            return _build(text, cfg.assume_year, month, int(m[2]), h, mi, s, micro, precision, None, cfg)
    except ValueError as exc:
        return _invalid(text, str(exc))

    return _invalid(text, "unrecognised timestamp format")