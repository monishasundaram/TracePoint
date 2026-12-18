from tests.evidence_helpers import API, make_case, process_all, upload_one


def _upload_text(actor, db_session, investigation_id, filename, text):
    evidence = upload_one(actor, investigation_id, filename, text.encode("utf-8"), "text/plain")
    process_all(db_session)
    return evidence


def test_assistant_status_requires_auth_and_defaults_to_search_only(make_client, new_user):
    client = make_client()
    assert client.get(f"{API}/assistant/status").status_code == 401
    actor = new_user("assistant-status@example.com")
    response = actor.get(f"{API}/assistant/status")
    assert response.status_code == 200, response.text
    assert response.json()["configured"] is False
    assert response.json()["mode"] == "search_only"


def test_conversation_deterministic_answer_search_and_history(new_user, db_session):
    actor = new_user("assistant-case@example.com")
    investigation_id = make_case(actor, "Assistant case")
    evidence = _upload_text(
        actor, db_session, investigation_id, "notes.txt",
        "Silver comet marker indicates a sample record for controlled retrieval.\n",
    )
    base = f"{API}/investigations/{investigation_id}/assistant"

    status = actor.get(f"{API}/assistant/status")
    assert status.status_code == 200 and status.json()["configured"] is False
    assert status.json()["mode"] == "search_only"

    created = actor.post(f"{base}/conversations", json={"title": "Review"})
    assert created.status_code == 201, created.text
    conversation_id = created.json()["id"]

    answer = actor.post(
        f"{base}/conversations/{conversation_id}/messages",
        json={"content": "How many evidence files are in this investigation?"},
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["mode"] == "deterministic"
    assert "1 evidence record" in answer.json()["content"]
    assert answer.json()["disclaimer"] == "AI-assisted analysis — not forensic proof."

    search = actor.post(f"{base}/search", json={"query": "silver comet marker"})
    assert search.status_code == 200, search.text
    assert search.json()["items"]
    assert search.json()["items"][0]["record_type"] == "evidence_chunk"
    assert search.json()["items"][0]["ref"].startswith("EV-")

    search_answer = actor.post(
        f"{base}/conversations/{conversation_id}/messages",
        json={"content": "Summarize the silver comet marker"},
    )
    assert search_answer.status_code == 200, search_answer.text
    assert search_answer.json()["mode"] == "search_only"
    assert search_answer.json()["citations"]
    assert evidence["id"]

    detail = actor.get(f"{base}/conversations/{conversation_id}")
    assert detail.status_code == 200, detail.text
    assert [message["role"] for message in detail.json()["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail.json()["messages"][-1]["citations"]


def test_assistant_membership_and_retrieval_are_investigation_scoped(new_user, db_session):
    actor_a = new_user("assistant-scope-a@example.com")
    actor_b = new_user("assistant-scope-b@example.com")
    inv_a = make_case(actor_a, "Assistant A")
    inv_b = make_case(actor_b, "Assistant B")
    _upload_text(actor_b, db_session, inv_b, "private.txt", "quartz lantern unique secret phrase")

    foreign_path = f"{API}/investigations/{inv_a}/assistant"
    assert actor_b.get(f"{foreign_path}/conversations").status_code == 404
    own_path = f"{API}/investigations/{inv_a}/assistant"
    result = actor_a.post(f"{own_path}/search", json={"query": "quartz lantern unique secret"})
    assert result.status_code == 200, result.text
    assert result.json()["items"] == []


def test_report_draft_is_persisted_as_conversation(new_user):
    actor = new_user("assistant-draft@example.com")
    investigation_id = make_case(actor, "Draft case")
    base = f"{API}/investigations/{investigation_id}/assistant"
    draft = actor.post(f"{base}/report-draft")
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["conversation_id"] and body["title"] == "Preliminary narrative draft"
    detail = actor.get(f"{base}/conversations/{body['conversation_id']}")
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) == 2


def test_configured_provider_returns_validated_llm_mode(new_user, db_session, monkeypatch):
    from app.services import assistant_service

    class FakeProvider:
        name = "test-provider"
        model = "test-model"

        def generate(self, system, user):
            assert "BEGIN INVESTIGATION RECORDS" in user
            return (
                '{"facts":[{"text":"The marker appears in the retrieved record.",'
                '"refs":["EV-0001 chunk 1"]}],"observations":[],"hypotheses":[],'
                '"recommendations":[],"insufficient_evidence":[]}'
            )

    monkeypatch.setattr(assistant_service, "_configured_provider", lambda: FakeProvider())
    actor = new_user("assistant-llm@example.com")
    investigation_id = make_case(actor, "Assistant LLM case")
    _upload_text(actor, db_session, investigation_id, "marker.txt", "marker signal found in retained record")
    base = f"{API}/investigations/{investigation_id}/assistant"
    conversation = actor.post(f"{base}/conversations", json={"title": "Provider test"})
    assert conversation.status_code == 201, conversation.text

    answer = actor.post(
        f"{base}/conversations/{conversation.json()['id']}/messages",
        json={"content": "Describe the marker signal"},
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["mode"] == "llm"
    assert answer.json()["citations"][0]["ref"] == "EV-0001 chunk 1"
    assert answer.json()["content"].startswith("Facts:")
