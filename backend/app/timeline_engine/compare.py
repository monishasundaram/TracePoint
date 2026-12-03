"""Side-by-side comparison of events from several evidence sources. Standard library only."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.timeline_engine.anomalies import EventPoint


@dataclass
class SourceSummary:
    evidence_id: str
    total: int
    dated: int
    undated: int
    first: datetime | None
    last: datetime | None
    assumed_tz: int


@dataclass
class CompareResult:
    sources: list[SourceSummary]
    overlap_start: datetime | None
    overlap_end: datetime | None
    events_in_overlap: dict[str, int]
    merged: list[EventPoint]
    merged_truncated: bool
    notes: list[str] = field(default_factory=list)


def compare_sources(
    points: list[EventPoint], evidence_ids: list[str], *, merged_limit: int = 500
) -> CompareResult:
    wanted = set(evidence_ids)
    by_source: dict[str, list[EventPoint]] = {eid: [] for eid in evidence_ids}
    for p in points:
        if p.evidence_id in wanted:
            by_source[p.evidence_id].append(p)

    sources: list[SourceSummary] = []
    for eid in evidence_ids:
        pts = by_source[eid]
        dated = [p for p in pts if p.status == "parsed" and p.occurred_at is not None]
        times = [p.occurred_at for p in dated]
        sources.append(SourceSummary(
            eid, len(pts), len(dated), len(pts) - len(dated),
            min(times) if times else None, max(times) if times else None,
            sum(1 for p in dated if p.tz_basis == "assumed_utc"),
        ))

    notes: list[str] = []
    for s in sources:
        if s.dated == 0:
            notes.append(f"Source {s.evidence_id} has no dated events and cannot be aligned.")
        if s.assumed_tz:
            notes.append(
                f"Source {s.evidence_id}: {s.assumed_tz} event(s) have an assumed UTC time zone, so alignment "
                "with other sources may be offset by the real zone difference."
            )
    usable = [s for s in sources if s.dated]
    start = end = None
    in_overlap: dict[str, int] = {s.evidence_id: 0 for s in sources}
    merged: list[EventPoint] = []
    truncated = False
    if len(usable) >= 2:
        start = max(s.first for s in usable)
        end = min(s.last for s in usable)
        if start > end:
            notes.append("The selected sources do not overlap in time.")
            start = end = None
        else:
            window = [
                p for s in usable for p in by_source[s.evidence_id]
                if p.status == "parsed" and p.occurred_at is not None and start <= p.occurred_at <= end
            ]
            window.sort(key=lambda p: (p.occurred_at, p.evidence_id or "", p.id))
            for p in window:
                in_overlap[p.evidence_id] += 1
            truncated = len(window) > merged_limit
            merged = window[:merged_limit]
    elif len(usable) < 2:
        notes.append("At least two sources with dated events are needed to compare them.")
    return CompareResult(sources, start, end, in_overlap, merged, truncated, notes)