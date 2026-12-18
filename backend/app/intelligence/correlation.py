from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
from itertools import combinations
from typing import Iterable

from app.graph_engine.rules import TimeRecord, close_event_pairs


@dataclass(frozen=True)
class CorrelationProposal:
    src_type: str
    src_id: str
    dst_type: str
    dst_id: str
    relation_type: str
    rule_id: str
    rationale: str
    confidence: float
    supporting: dict


def shared_entity_proposals(
    occurrences: Iterable[dict], *, limit: int = 2000
) -> list[CorrelationProposal]:
    """Propose case-local evidence links when structured records share a first-class entity."""
    by_entity: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for occurrence in occurrences:
        by_entity[str(occurrence["entity_id"])][str(occurrence["evidence_id"])].append(occurrence)

    by_evidence_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for entity_id, evidence_map in sorted(by_entity.items()):
        evidence_ids = sorted(evidence_map)
        for left_id, right_id in combinations(evidence_ids, 2):
            left = sorted(evidence_map[left_id], key=lambda item: item["event_id"])[0]
            right = sorted(evidence_map[right_id], key=lambda item: item["event_id"])[0]
            by_evidence_pair[(left_id, right_id)].append({
                "entity_id": entity_id, "left_event_id": left["event_id"],
                "right_event_id": right["event_id"], "entity_type": left["entity_type"],
            })

    proposals = []
    for (left_id, right_id), supports in sorted(by_evidence_pair.items()):
        if len(proposals) >= limit:
            break
        proposals.append(CorrelationProposal(
            src_type="evidence", src_id=left_id, dst_type="evidence", dst_id=right_id,
            relation_type="associated_with", rule_id="R-ENTITY-MENTION@1",
            rationale=("Structured fields in both evidence sources refer to the same extracted entity. "
                       "A shared value is a heuristic association, not proof of common origin."),
            confidence=0.75,
            supporting={"entities": supports},
        ))
    return proposals


def shared_metadata_proposals(
    metadata_rows: Iterable[tuple[object, str]], *, limit: int = 2000
) -> list[CorrelationProposal]:
    """Compare a small allowlist of stable metadata fields without returning raw values."""
    by_value: dict[tuple[str, str, str], dict[str, list[object]]] = defaultdict(lambda: defaultdict(list))
    for metadata, _job_id in metadata_rows:
        key = str(metadata.key).casefold().strip()
        value = metadata.value
        if key not in {"make", "manufacturer", "model", "device_model", "camera_model", "software"}:
            continue
        if isinstance(value, bool) or value is None or isinstance(value, (dict, list)):
            continue
        if not isinstance(value, (str, int, float)):
            continue
        normalized = " ".join(str(value).split()).casefold()
        if len(normalized) < 2 or normalized in {"unknown", "none", "null", "n/a", "na"}:
            continue
        evidence_id = str(metadata.evidence_id)
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        by_value[(str(metadata.namespace), key, digest)][evidence_id].append(metadata)

    by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for (namespace, key, value_hash), evidence_map in sorted(by_value.items()):
        for left_id, right_id in combinations(sorted(evidence_map), 2):
            left = min(evidence_map[left_id], key=lambda row: str(row.id))
            right = min(evidence_map[right_id], key=lambda row: str(row.id))
            by_pair[(left_id, right_id)].append({
                "namespace": namespace, "key": key, "value_sha256": value_hash,
                "metadata_ids": [str(left.id), str(right.id)],
            })

    proposals = []
    for (left_id, right_id), supports in sorted(by_pair.items()):
        if len(proposals) >= limit:
            break
        proposals.append(CorrelationProposal(
            src_type="evidence", src_id=left_id, dst_type="evidence", dst_id=right_id,
            relation_type="shares_metadata_with", rule_id="R-META-SHARED@1",
            rationale=("The latest successful processing results contain an identical allowlisted "
                       "metadata value. Common device/software values can be shared by many sources; "
                       "this is a heuristic lead, not proof of common origin."),
            confidence=0.6, supporting={"metadata": supports},
        ))
    return proposals


def time_proximity_proposals(
    records: Iterable[TimeRecord], *, window_seconds: int = 120, limit: int = 2000
) -> list[CorrelationProposal]:
    result = []
    for pair in close_event_pairs(records, window_seconds=window_seconds, limit=limit):
        result.append(CorrelationProposal(
            src_type="event", src_id=pair.earlier_event_id,
            dst_type="event", dst_id=pair.later_event_id,
            relation_type="associated_with", rule_id="R-TIME-PROX@1",
            rationale=(f"These events are {pair.delta_seconds:g} seconds apart (rule window: "
                       f"{window_seconds} seconds). Temporal proximity alone does not establish a relationship."),
            confidence=max(0.5, round(1 - pair.delta_seconds / (2 * window_seconds), 2)),
            supporting={
                "earlier_evidence_id": pair.earlier_evidence_id,
                "later_evidence_id": pair.later_evidence_id,
                "delta_seconds": round(pair.delta_seconds, 3),
            },
        ))
    return result
