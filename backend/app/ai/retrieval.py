from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Evidence, EvidenceChunk, Event, InvestigationNote

_MAX_EXCERPT = 1400


def _clip(value: str, limit: int = _MAX_EXCERPT) -> str:
    return " ".join((value or "").split())[:limit]


def _chunk_ref(evidence_no: int, locator: dict[str, Any], chunk_index: int) -> str:
    page = locator.get("page")
    if isinstance(page, int) and page > 0:
        return f"EV-{evidence_no:04d} p.{page}"
    return f"EV-{evidence_no:04d} chunk {chunk_index + 1}"


def _fts_query(query: str):
    # A natural-language question often contains filler words absent from the record. OR-ing
    # safe lexemes preserves useful recall; all user-controlled values remain bound parameters.
    tokens = list(dict.fromkeys(re.findall(r"[^\W_]+", query, flags=re.UNICODE)))[:20]
    if not tokens:
        return None
    return func.to_tsquery("simple", " | ".join(tokens))


def search_records(
    db: Session,
    investigation_id: uuid.UUID,
    query: str,
    *,
    limit: int = 10,
    evidence_id: uuid.UUID | None = None,
    category: str | None = None,
    record_types: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Search only records owned by investigation_id; the scope is always part of SQL."""
    query = " ".join(query.split())[:2000]
    limit = max(1, min(limit, 30))
    allowed = set(record_types or ["evidence_chunk", "event", "note"])
    if not query or not any(ch.isalnum() for ch in query):
        return []
    tsquery = _fts_query(query)
    if tsquery is None:
        return []
    rows: list[dict[str, Any]] = []

    if "evidence_chunk" in allowed:
        stmt = (
            select(EvidenceChunk, Evidence.evidence_no, Evidence.category, func.ts_rank(EvidenceChunk.search_vector, tsquery))
            .join(Evidence, Evidence.id == EvidenceChunk.evidence_id)
            .where(
                Evidence.investigation_id == investigation_id,
                EvidenceChunk.search_vector.op("@@")(tsquery),
            )
        )
        if evidence_id is not None:
            stmt = stmt.where(Evidence.id == evidence_id)
        if category:
            stmt = stmt.where(Evidence.category == category)
        for chunk, evidence_no, _category, score in db.execute(stmt.limit(limit * 3)):
            locator = dict(chunk.locator or {})
            rows.append({
                "ref": _chunk_ref(evidence_no, locator, chunk.chunk_index),
                "record_type": "evidence_chunk", "record_id": chunk.id,
                "locator": locator, "excerpt": _clip(chunk.content), "score": float(score or 0),
                "evidence_id": chunk.evidence_id,
            })

    if "event" in allowed:
        stmt = select(Event, func.ts_rank(Event.search_vector, tsquery)).where(
            Event.investigation_id == investigation_id,
            Event.search_vector.op("@@")(tsquery),
        )
        if evidence_id is not None:
            stmt = stmt.where(Event.evidence_id == evidence_id)
        if category:
            stmt = stmt.where(Event.category == category)
        for event, score in db.execute(stmt.limit(limit * 3)):
            rows.append({
                "ref": event.display_id, "record_type": "event", "record_id": event.id,
                "locator": event.source_locator,
                "excerpt": _clip(f"{event.title}. {event.description}"), "score": float(score or 0),
                "occurred_at": event.occurred_at_utc.isoformat() if event.occurred_at_utc else None,
                "timestamp_status": event.timestamp_status.value,
            })

    if "note" in allowed and evidence_id is None:
        vector = func.to_tsvector("simple", InvestigationNote.body)
        stmt = select(InvestigationNote, func.ts_rank(vector, tsquery)).where(
            InvestigationNote.investigation_id == investigation_id,
            vector.op("@@")(tsquery),
        )
        for note, score in db.execute(stmt.limit(limit * 3)):
            rows.append({
                "ref": f"NOTE-{str(note.id)}", "record_type": "note", "record_id": note.id,
                "locator": {"created_at": note.created_at.isoformat()},
                "excerpt": _clip(note.body), "score": float(score or 0),
            })

    rows.sort(key=lambda row: (-row["score"], row["record_type"], str(row["record_id"])))
    return rows[:limit]


def trace_for(query: str, results: list[dict[str, Any]], *, evidence_id: uuid.UUID | None = None,
              category: str | None = None, record_types: list[str] | None = None) -> dict[str, Any]:
    return {
        "query": query[:2000],
        "filters": {"evidence_id": str(evidence_id) if evidence_id else None,
                    "category": category, "record_types": record_types or ["evidence_chunk", "event", "note"]},
        "records": [{"ref": row["ref"], "record_type": row["record_type"],
                     "record_id": str(row["record_id"]), "score": row["score"]} for row in results],
    }
