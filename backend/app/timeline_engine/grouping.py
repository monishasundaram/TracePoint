from __future__ import annotations

from datetime import datetime, timezone


def minute_group_key(evidence_id: str, occurred_at: datetime | None) -> str | None:
    """Events from the same evidence item within the same UTC minute share a group.
    A deterministic, explainable rule; undated events are never grouped."""
    if occurred_at is None:
        return None
    return f"{evidence_id}:{occurred_at.astimezone(timezone.utc):%Y%m%d%H%M}"