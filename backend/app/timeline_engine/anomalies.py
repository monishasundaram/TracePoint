"""Transparent, rule-based timeline checks. Standard library only.

These are heuristics with visible parameters, NOT validated predictions and NOT evidence of
wrongdoing: an out-of-order log, a quiet period or a burst of activity all have ordinary
explanations. Every result names its rule, lists the events behind it and says what was
measured, so an investigator can check it by hand.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any, Iterable

UTC = timezone.utc
HEURISTIC_NOTICE = "Heuristic rule with fixed parameters; not a validated detector and not proof of anything."


@dataclass(frozen=True)
class EventPoint:
    id: str
    evidence_id: str | None
    occurred_at: datetime | None
    status: str  # parsed | missing | ambiguous | invalid
    tz_basis: str
    origin: str  # extracted | manual | inferred
    seq: int | None = None  # position inside the source file (row / line / record number)
    title: str = ""


@dataclass(frozen=True)
class AnomalyParams:
    order_tolerance_seconds: int = 1
    gap_factor: float = 10.0
    gap_min_seconds: int = 3600
    gap_min_events: int = 20
    density_bucket_seconds: int = 60
    density_min_buckets: int = 10
    density_min_count: int = 10
    density_mad_multiplier: float = 6.0
    future_margin_seconds: int = 86400
    max_items_per_rule: int = 100
    max_event_ids: int = 20


@dataclass
class Anomaly:
    rule_id: str
    title: str
    severity: str  # info | warning
    description: str
    evidence_id: str | None
    event_ids: list[str]
    details: dict[str, Any] = field(default_factory=dict)
    notice: str = HEURISTIC_NOTICE


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def _by_source(points: Iterable[EventPoint]) -> dict[str, list[EventPoint]]:
    groups: dict[str, list[EventPoint]] = defaultdict(list)
    for p in points:
        if p.evidence_id is not None and p.origin == "extracted":
            groups[p.evidence_id].append(p)
    return groups


def _cap(items: list[Anomaly], limit: int, rule_id: str, evidence_id: str | None) -> list[Anomaly]:
    if len(items) <= limit:
        return items
    kept = items[:limit]
    kept.append(Anomaly(rule_id, "More results not listed", "info",
                        f"{len(items) - limit} further result(s) of this rule are not listed.",
                        evidence_id, [], {"omitted": len(items) - limit}))
    return kept


def detect_anomalies(
    points: Iterable[EventPoint], *, now: datetime, params: AnomalyParams = AnomalyParams()
) -> list[Anomaly]:
    points = list(points)
    sources = _by_source(points)
    found: list[Anomaly] = []
    for evidence_id, pts in sorted(sources.items()):
        dated = [p for p in pts if p.status == "parsed" and p.occurred_at is not None]
        found += _cap(_rule_order(evidence_id, pts, params), params.max_items_per_rule, "R-ORDER-001", evidence_id)
        found += _cap(_rule_gaps(evidence_id, dated, params), params.max_items_per_rule, "R-GAP-001", evidence_id)
        found += _cap(_rule_density(evidence_id, dated, params), params.max_items_per_rule, "R-DENSITY-001", evidence_id)
        found += _rule_undated(evidence_id, pts, params)
        found += _rule_assumed_tz(evidence_id, dated, params)
    found += _rule_future(points, now, params)
    return found


def _rule_order(evidence_id: str, pts: list[EventPoint], params: AnomalyParams) -> list[Anomaly]:
    seq = sorted((p for p in pts if p.seq is not None and p.status == "parsed" and p.occurred_at), key=lambda p: p.seq)
    out = []
    tolerance = timedelta(seconds=params.order_tolerance_seconds)
    for prev, cur in zip(seq, seq[1:]):
        if cur.occurred_at < prev.occurred_at - tolerance:
            back = int((prev.occurred_at - cur.occurred_at).total_seconds())
            out.append(Anomaly(
                "R-ORDER-001", "Record out of chronological order", "info",
                f"Record {cur.seq} is dated {back}s earlier than the record before it (record {prev.seq}).",
                evidence_id, [prev.id, cur.id],
                {"backwards_seconds": back, "records": [prev.seq, cur.seq], "tolerance_seconds": params.order_tolerance_seconds},
            ))
    return out


def _rule_gaps(evidence_id: str, dated: list[EventPoint], params: AnomalyParams) -> list[Anomaly]:
    if len(dated) < params.gap_min_events:
        return []
    ordered = sorted(dated, key=lambda p: p.occurred_at)
    intervals = [(b.occurred_at - a.occurred_at).total_seconds() for a, b in zip(ordered, ordered[1:])]
    typical = median(intervals)
    threshold = max(float(params.gap_min_seconds), params.gap_factor * typical)
    out = []
    for (a, b), gap in zip(zip(ordered, ordered[1:]), intervals):
        if gap > threshold:
            out.append(Anomaly(
                "R-GAP-001", "Unexpected gap between events", "info",
                f"No events for {int(gap)}s between {_iso(a.occurred_at)} and {_iso(b.occurred_at)} "
                f"(typical interval {typical:g}s; flagged above {threshold:g}s).",
                evidence_id, [a.id, b.id],
                {"start": _iso(a.occurred_at), "end": _iso(b.occurred_at), "duration_seconds": int(gap),
                 "median_interval_seconds": typical, "threshold_seconds": threshold,
                 "gap_factor": params.gap_factor, "gap_min_seconds": params.gap_min_seconds},
            ))
    return out


def _rule_density(evidence_id: str, dated: list[EventPoint], params: AnomalyParams) -> list[Anomaly]:
    buckets: dict[int, list[EventPoint]] = defaultdict(list)
    for p in dated:
        buckets[int(p.occurred_at.timestamp()) // params.density_bucket_seconds].append(p)
    if len(buckets) < params.density_min_buckets:
        return []
    counts = [len(v) for v in buckets.values()]
    med = median(counts)
    mad = median([abs(c - med) for c in counts])
    threshold = max(float(params.density_min_count), med + params.density_mad_multiplier * max(mad, 1.0))
    out = []
    for key, members in sorted(buckets.items(), key=lambda kv: -len(kv[1])):
        if len(members) > threshold:
            start = datetime.fromtimestamp(key * params.density_bucket_seconds, UTC)
            out.append(Anomaly(
                "R-DENSITY-001", "Unusually many events in a short period", "info",
                f"{len(members)} events in the {params.density_bucket_seconds}s starting {_iso(start)} "
                f"(median per active period {med:g}; flagged above {threshold:g}).",
                evidence_id, [m.id for m in members[: params.max_event_ids]],
                {"bucket_start": _iso(start), "bucket_seconds": params.density_bucket_seconds,
                 "count": len(members), "median_count": med, "threshold": threshold},
            ))
    return out


def _rule_undated(evidence_id: str, pts: list[EventPoint], params: AnomalyParams) -> list[Anomaly]:
    out = []
    for status, severity in (("ambiguous", "warning"), ("invalid", "warning"), ("missing", "info")):
        members = [p for p in pts if p.status == status]
        if members:
            out.append(Anomaly(
                "R-TS-001", f"Events with {status} timestamps", severity,
                f"{len(members)} event(s) from this source have {status} timestamps and cannot be placed on the timeline.",
                evidence_id, [m.id for m in members[: params.max_event_ids]],
                {"status": status, "count": len(members)},
            ))
    return out


def _rule_assumed_tz(evidence_id: str, dated: list[EventPoint], params: AnomalyParams) -> list[Anomaly]:
    members = [p for p in dated if p.tz_basis == "assumed_utc"]
    if not members:
        return []
    return [Anomaly(
        "R-TZ-001", "Time zone was assumed", "info",
        f"{len(members)} event(s) have no time zone in the data or the mapping, so UTC was assumed. "
        "Comparisons with other sources may be offset by the real zone difference.",
        evidence_id, [m.id for m in members[: params.max_event_ids]],
        {"count": len(members), "assumed": "UTC"},
    )]


def _rule_future(points: list[EventPoint], now: datetime, params: AnomalyParams) -> list[Anomaly]:
    limit = now + timedelta(seconds=params.future_margin_seconds)
    by_source: dict[str | None, list[EventPoint]] = defaultdict(list)
    for p in points:
        if p.status == "parsed" and p.occurred_at is not None and p.occurred_at > limit:
            by_source[p.evidence_id].append(p)
    out = []
    for evidence_id, members in sorted(by_source.items(), key=lambda kv: str(kv[0])):
        latest = max(m.occurred_at for m in members)
        out.append(Anomaly(
            "R-FUTURE-001", "Timestamps in the future", "warning",
            f"{len(members)} event(s) are dated more than {params.future_margin_seconds // 3600}h after the time of "
            f"this check (latest {_iso(latest)}). A wrong clock, wrong time zone or wrong date order are common causes.",
            evidence_id, [m.id for m in members[: params.max_event_ids]],
            {"count": len(members), "latest": _iso(latest), "checked_at": _iso(now)},
        ))
    return out


# ----------------------------------------------------------- metadata checks
_EXIF_DT = re.compile(r"^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})$")
_MAX_ZONE_SHIFT = timedelta(hours=14)


def parse_exif_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    m = _EXIF_DT.match(value.strip())
    if not m:
        return None
    try:
        return datetime(*[int(g) for g in m.groups()])
    except ValueError:
        return None


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _offset(value: str | None) -> timezone | None:
    if not value:
        return None
    m = re.match(r"^([+-])(\d{2}):(\d{2})$", value.strip())
    if not m:
        return None
    delta = timedelta(hours=int(m[2]), minutes=int(m[3]))
    return timezone(delta if m[1] == "+" else -delta)


def check_metadata_dates(
    *, evidence_id: str, label: str, uploaded_at: datetime,
    pdf_creation_iso: str | None = None, pdf_modification_iso: str | None = None,
    exif_datetime_original: str | None = None, exif_offset: str | None = None,
) -> list[Anomaly]:
    """Timestamp inconsistencies inside one item's own metadata."""
    out: list[Anomaly] = []
    created, modified = _parse_iso(pdf_creation_iso), _parse_iso(pdf_modification_iso)
    if created and modified and (created.tzinfo is None) == (modified.tzinfo is None):
        if modified < created - timedelta(seconds=1):
            out.append(Anomaly(
                "R-META-001", "PDF modified before it was created", "warning",
                f"{label}: the modification date ({pdf_modification_iso}) is earlier than the creation date ({pdf_creation_iso}).",
                evidence_id, [], {"creation": pdf_creation_iso, "modification": pdf_modification_iso},
            ))
    captured = parse_exif_datetime(exif_datetime_original)
    if captured is not None:
        zone = _offset(exif_offset)
        if zone is not None:
            instant = captured.replace(tzinfo=zone)
            ahead = instant - uploaded_at
            tolerance, basis = timedelta(minutes=5), f"using the recorded offset {exif_offset}"
        else:
            instant = captured.replace(tzinfo=UTC)
            ahead = instant - uploaded_at - _MAX_ZONE_SHIFT
            tolerance, basis = timedelta(0), "even allowing for any time zone (the capture time has no zone)"
        if ahead > tolerance:
            out.append(Anomaly(
                "R-META-002", "Capture time is later than the upload time", "warning",
                f"{label}: the camera date {exif_datetime_original} is later than the time the file was uploaded, {basis}.",
                evidence_id, [], {"exif_datetime_original": exif_datetime_original, "exif_offset": exif_offset,
                                  "uploaded_at": _iso(uploaded_at)},
            ))
    return out