from __future__ import annotations

import re
from typing import Any

from app.schemas.assistant import AssistantSections, SectionItem

_BLOCKED = (
    re.compile(r"\b(?:is|are|was|were)\s+guilty\b", re.IGNORECASE),
    re.compile(r"\bcommitted\s+(?:the\s+)?crime\b", re.IGNORECASE),
    re.compile(r"\b(?:is|was)\s+the\s+perpetrator\b", re.IGNORECASE),
    re.compile(r"\bculpab(?:le|ility)\b", re.IGNORECASE),
)
_REF_TOKEN = re.compile(r"\b(?:EV-\d{4}(?:\s+p\.\d+|\s+chunk\s+\d+)?|EVT-\d{4}|NOTE-[0-9a-fA-F-]{36})\b")
_SECTION_NAMES = ("facts", "observations", "hypotheses", "recommendations", "insufficient_evidence")


def validate_sections(raw: Any, records: list[dict[str, Any]]) -> tuple[AssistantSections, list[dict[str, Any]], dict[str, Any]]:
    """Keep only citations from this retrieval set; never trust provider-supplied source records."""
    by_ref = {str(row["ref"]): row for row in records}
    dropped: list[str] = []
    blocked: list[str] = []
    downgraded = 0
    result: dict[str, list[dict[str, Any]]] = {name: [] for name in _SECTION_NAMES}
    source = raw if isinstance(raw, dict) else {}

    for section in _SECTION_NAMES:
        items = source.get(section, [])
        if not isinstance(items, list):
            continue
        for item in items[:30]:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                continue
            text = item["text"].strip()[:4000]
            if not text:
                continue
            blocked_match = next((pattern.search(text) for pattern in _BLOCKED if pattern.search(text)), None)
            if blocked_match:
                blocked.append(blocked_match.group(0)[:160])
                continue
            raw_refs = item.get("refs", [])
            if not isinstance(raw_refs, list):
                raw_refs = []
            raw_refs = [str(ref) for ref in raw_refs] + _REF_TOKEN.findall(text)
            refs: list[str] = []
            for ref in raw_refs:
                if ref in by_ref:
                    if ref not in refs:
                        refs.append(ref)
                elif ref not in dropped:
                    dropped.append(ref[:200])
            # Citation-like text not in the retrieved set is never echoed to the user.
            text = _REF_TOKEN.sub(lambda match: match.group(0) if match.group(0) in by_ref else "", text)
            target = section
            if section == "facts" and not refs:
                target = "observations"
                downgraded += 1
            result[target].append(SectionItem(text=text.strip(), refs=refs).model_dump())

    citations = []
    used = {ref for items in result.values() for item in items for ref in item["refs"]}
    for ref in sorted(used):
        row = by_ref[ref]
        citations.append({
            "ref": ref,
            "record_type": row["record_type"],
            "record_id": str(row["record_id"]),
            "locator": row.get("locator"),
        })
    metadata = {"dropped_refs": dropped, "downgraded": downgraded, "blocked_phrases": blocked}
    return AssistantSections(**result), citations, metadata


def render_sections(sections: AssistantSections) -> str:
    labels = {
        "facts": "Facts", "observations": "Observations", "hypotheses": "Hypotheses",
        "recommendations": "Recommendations", "insufficient_evidence": "Insufficient evidence",
    }
    chunks: list[str] = []
    for name, label in labels.items():
        items = getattr(sections, name)
        if items:
            chunks.append(label + ":\n" + "\n".join(
                "- " + item.text + (" [" + ", ".join(item.refs) + "]" if item.refs else "")
                for item in items
            ))
    return "\n\n".join(chunks) or "No validated answer could be generated from the retrieved records."
