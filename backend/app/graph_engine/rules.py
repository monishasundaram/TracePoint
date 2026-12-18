from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable


# Only exact, structured field names are interpreted. Free-form text values are never scanned.
_FIELD_TYPES = {
    "ip": "ip_address", "ip_address": "ip_address", "src_ip": "ip_address",
    "dst_ip": "ip_address", "source_ip": "ip_address", "destination_ip": "ip_address",
    "remote_ip": "ip_address", "local_ip": "ip_address",
    "user": "person", "username": "person", "user_name": "person", "person": "person",
    "actor": "person", "account": "account", "account_id": "account", "account_name": "account",
    "device": "device", "device_id": "device", "device_name": "device", "host": "device",
    "hostname": "device", "machine": "device", "computer": "device",
    "app": "application", "application": "application", "process": "application",
    "process_name": "application",
}
_KEY_SEP = re.compile(r"[^a-z0-9]+")
_IGNORED_VALUES = {"", "unknown", "null", "none", "n/a", "na", "-", "<unknown>"}


@dataclass(frozen=True)
class StructuredEntityValue:
    entity_type: str
    label: str
    normalized_value: str
    field: str


def _scalar_text(value: Any) -> str | None:
    if isinstance(value, bool) or value is None or isinstance(value, (dict, list)):
        return None
    if not isinstance(value, (str, int, float)):
        return None
    label = " ".join(str(value).split()).strip()
    if not label or len(label) > 200 or label.casefold() in _IGNORED_VALUES:
        return None
    return label


def _walk_fields(record: Any, prefix: str = "", depth: int = 0):
    if depth > 5:
        return
    if isinstance(record, dict):
        for key, value in record.items():
            key_text = str(key)
            path = f"{prefix}.{key_text}" if prefix else key_text
            if isinstance(value, (dict, list)):
                yield from _walk_fields(value, path, depth + 1)
            else:
                yield path, key_text, value
    elif isinstance(record, list):
        for index, value in enumerate(record[:100]):
            if isinstance(value, (dict, list)):
                yield from _walk_fields(value, f"{prefix}[{index}]", depth + 1)


def extract_structured_entities(record: Any) -> list[StructuredEntityValue]:
    """Read entity values only from explicitly recognized object keys, never narrative text."""
    found: dict[tuple[str, str], StructuredEntityValue] = {}
    for path, key, value in _walk_fields(record):
        field = _KEY_SEP.sub("_", key.casefold()).strip("_")
        entity_type = _FIELD_TYPES.get(field)
        label = _scalar_text(value)
        if entity_type is None or label is None:
            continue
        normalized = label.casefold()
        if entity_type == "ip_address":
            try:
                normalized = ipaddress.ip_address(label).compressed.casefold()
            except ValueError:
                continue
        key_tuple = (entity_type, normalized)
        found.setdefault(key_tuple, StructuredEntityValue(entity_type, label, normalized, path))
    return [found[k] for k in sorted(found)]


@dataclass(frozen=True)
class TimeRecord:
    event_id: str
    evidence_id: str
    occurred_at: datetime


@dataclass(frozen=True)
class TimePair:
    earlier_event_id: str
    later_event_id: str
    earlier_evidence_id: str
    later_evidence_id: str
    delta_seconds: float


def close_event_pairs(records: Iterable[TimeRecord], *, window_seconds: int = 120, limit: int = 2000) -> list[TimePair]:
    """Return cross-evidence event pairs within a bounded time window, in deterministic order."""
    if window_seconds < 1 or limit < 1:
        raise ValueError("window_seconds and limit must be positive")
    ordered = sorted(
        records,
        key=lambda r: (r.occurred_at.astimezone(timezone.utc), r.evidence_id, r.event_id),
    )
    active: list[TimeRecord] = []
    pairs: list[TimePair] = []
    for current in ordered:
        current_utc = current.occurred_at.astimezone(timezone.utc)
        active = [
            prior for prior in active
            if (current_utc - prior.occurred_at.astimezone(timezone.utc)).total_seconds() <= window_seconds
        ]
        for prior in active:
            if prior.evidence_id == current.evidence_id:
                continue
            delta = (current_utc - prior.occurred_at.astimezone(timezone.utc)).total_seconds()
            pairs.append(TimePair(
                prior.event_id, current.event_id, prior.evidence_id, current.evidence_id, delta
            ))
            if len(pairs) >= limit:
                return pairs
        active.append(current)
    return pairs
