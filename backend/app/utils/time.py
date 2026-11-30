from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime) -> str:
    """Canonical UTC ISO-8601 string with microseconds. Naive datetimes are rejected."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime is not allowed; attach a timezone first")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")