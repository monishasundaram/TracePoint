import uuid

from app.ai.validator import render_sections, validate_sections


def test_fabricated_reference_is_removed_and_uncited_fact_is_downgraded():
    source_id = uuid.uuid4()
    records = [{
        "ref": "EV-0007 p.2", "record_type": "evidence_chunk", "record_id": source_id,
        "locator": {"page": 2}, "excerpt": "Observed sample text", "score": 1.0,
    }]
    raw = {
        "facts": [
            {"text": "Supported assertion", "refs": ["EV-0007 p.2"]},
            {"text": "Unsupported assertion names EV-9999", "refs": ["EV-9999"]},
            {"text": "An uncited fact", "refs": []},
        ],
        "observations": [], "hypotheses": [], "recommendations": [], "insufficient_evidence": [],
    }
    sections, citations, validation = validate_sections(raw, records)
    assert [item.text for item in sections.facts] == ["Supported assertion"]
    assert len(sections.observations) == 2
    assert "EV-9999" not in render_sections(sections)
    assert validation["dropped_refs"] == ["EV-9999"]
    assert validation["downgraded"] == 2
    assert citations == [{
        "ref": "EV-0007 p.2", "record_type": "evidence_chunk",
        "record_id": str(source_id), "locator": {"page": 2},
    }]


def test_culpability_claims_are_withheld():
    sections, citations, validation = validate_sections({
        "facts": [{"text": "The suspect is guilty.", "refs": ["EV-0007"]}],
    }, [{"ref": "EV-0007", "record_type": "event", "record_id": uuid.uuid4()}])
    assert not sections.facts and not sections.observations and not citations
    assert validation["blocked_phrases"] == ["is guilty"]
