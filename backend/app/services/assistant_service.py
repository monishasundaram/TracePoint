from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.prompts import SYSTEM_PROMPT, user_prompt
from app.ai.providers.anthropic import AnthropicProvider
from app.ai.providers.base import ProviderError, ProviderSettings
from app.ai.providers.openai_compat import OpenAICompatibleProvider
from app.ai.retrieval import search_records, trace_for
from app.ai.validator import render_sections, validate_sections
from app.core.config import Settings, get_settings
from app.core.context import RequestContext
from app.core.errors import not_found
from app.models import (
    AiConversation, AiMessage, AiMessageRole, Evidence, Event, InvestigationNote,
)
from app.schemas.assistant import AssistantSections
from app.security.permissions import InvestigationAccess
from app.services.audit_service import append_audit, investigation_scope

DISCLAIMER = "AI-assisted analysis — not forensic proof."


def _configured_provider(settings: Settings | None = None):
    settings = settings or get_settings()
    provider = settings.assistant_provider
    if provider == "anthropic" and settings.anthropic_api_key:
        cfg = ProviderSettings("anthropic", settings.anthropic_api_key, settings.anthropic_model,
                              settings.anthropic_base_url, settings.assistant_timeout_seconds)
        return AnthropicProvider(cfg)
    if provider == "openai_compat" and settings.openai_compat_api_key:
        cfg = ProviderSettings("openai_compat", settings.openai_compat_api_key,
                              settings.openai_compat_model, settings.openai_compat_base_url,
                              settings.assistant_timeout_seconds)
        return OpenAICompatibleProvider(cfg)
    return None


def assistant_status(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    provider = _configured_provider(settings)
    return {
        "provider": provider.name if provider else "none",
        "configured": provider is not None,
        "mode": "llm" if provider is not None else "search_only",
    }


def _provider_json(text: str) -> dict[str, Any]:
    value = text.strip()
    if value.startswith("```"):
        value = re.sub(r"^```(?:json)?\s*|\s*```$", "", value, flags=re.IGNORECASE)
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _event_record(event: Event) -> dict[str, Any]:
    return {
        "ref": event.display_id, "record_type": "event", "record_id": event.id,
        "locator": event.source_locator,
        "excerpt": " ".join(f"{event.title}. {event.description}".split())[:1400],
        "score": 1.0,
        "occurred_at": event.occurred_at_utc.isoformat() if event.occurred_at_utc else None,
        "timestamp_status": event.timestamp_status.value,
    }


def _deterministic_answer(db: Session, investigation_id: uuid.UUID, question: str):
    q = question.casefold()
    count_intent = bool(re.search(r"\b(how many|count|number of|total)\b", q))
    if count_intent:
        if re.search(r"\b(events?|timeline|activities)\b", q):
            count = db.scalar(select(func.count()).select_from(Event).where(Event.investigation_id == investigation_id)) or 0
            label = "timeline event"
        elif re.search(r"\b(evidence|files?|documents?|uploads?)\b", q):
            count = db.scalar(select(func.count()).select_from(Evidence).where(Evidence.investigation_id == investigation_id)) or 0
            label = "evidence record"
        elif re.search(r"\b(notes?)\b", q):
            count = db.scalar(select(func.count()).select_from(InvestigationNote).where(InvestigationNote.investigation_id == investigation_id)) or 0
            label = "investigation note"
        else:
            return None
        answer = f"This investigation contains {count} {label}{'' if count == 1 else 's'}. The count was obtained directly from its database records."
        # The count query is retained in retrieval trace; no LLM-generated fact is asserted.
        return {"facts": [{"text": answer, "refs": []}]}, [], {"intent": "database_count", "count": count, "record_type": label}

    if re.search(r"\b(missing|undated|unresolved|ambiguous|invalid)\b", q) and re.search(r"\b(timestamp|time|date|event)\b", q):
        events = list(db.scalars(
            select(Event).where(Event.investigation_id == investigation_id, Event.timestamp_status != "parsed")
            .order_by(Event.event_no).limit(100)
        ))
        records = [_event_record(event) for event in events]
        items = [{
            "text": f"{event.display_id}: timestamp status is {event.timestamp_status.value}; {event.title}",
            "refs": [event.display_id],
        } for event in events]
        if not items:
            items = [{"text": "No events with missing, ambiguous, or invalid timestamps were found in this investigation.", "refs": []}]
        return {"facts": items}, records, {"intent": "missing_timestamps", "count": len(events)}

    dates = re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", question)
    if dates and re.search(r"\b(events?|timeline|happened|occurred|between|on)\b", q):
        try:
            start_date = date.fromisoformat(dates[0])
            end_date = date.fromisoformat(dates[1]) if len(dates) > 1 else start_date
        except ValueError:
            return None
        if end_date < start_date:
            start_date, end_date = end_date, start_date
        start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=timezone.utc)
        events = list(db.scalars(
            select(Event).where(
                Event.investigation_id == investigation_id,
                Event.occurred_at_utc >= start, Event.occurred_at_utc < end,
            ).order_by(Event.occurred_at_utc, Event.event_no).limit(100)
        ))
        records = [_event_record(event) for event in events]
        items = [{
            "text": f"{event.display_id}: {event.occurred_at_utc.isoformat()} — {event.title}",
            "refs": [event.display_id],
        } for event in events]
        if not items:
            items = [{"text": f"No dated events were found from {start_date.isoformat()} through {end_date.isoformat()}.", "refs": []}]
        return {"facts": items}, records, {"intent": "date_range_events", "start": start.isoformat(), "end_exclusive": end.isoformat(), "count": len(events)}
    return None


def _search_only_result(results: list[dict[str, Any]], provider_failed: bool = False):
    reason = (
        "The configured model provider was unavailable; generated analysis was not produced. "
        if provider_failed else "No model provider is configured. "
    )
    if results:
        reason += "Search-only results are excerpts from retrieved records:"
        observations = [{"text": row["excerpt"], "refs": [row["ref"]]} for row in results[:10]]
    else:
        reason += "No matching investigation records were found."
        observations = []
    raw = {"facts": [], "observations": observations, "hypotheses": [],
           "recommendations": [], "insufficient_evidence": []}
    return reason, raw


def _get_conversation(db: Session, investigation_id: uuid.UUID, conversation_id: uuid.UUID,
                      *, lock: bool = False) -> AiConversation:
    stmt = select(AiConversation).where(
        AiConversation.id == conversation_id,
        AiConversation.investigation_id == investigation_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise not_found("Assistant conversation not found")
    return row


def list_conversations(db: Session, investigation_id: uuid.UUID) -> list[AiConversation]:
    return list(db.scalars(
        select(AiConversation).where(AiConversation.investigation_id == investigation_id)
        .order_by(AiConversation.created_at.desc(), AiConversation.id.desc()).limit(100)
    ))


def create_conversation(db: Session, access: InvestigationAccess, title: str | None,
                        ctx: RequestContext) -> AiConversation:
    row = AiConversation(investigation_id=access.investigation.id, user_id=access.user.id, title=title)
    db.add(row)
    db.flush()
    append_audit(db, scope=investigation_scope(access.investigation.id),
                 action="assistant.conversation.create", actor_id=access.user.id,
                 target_type="ai_conversation", target_id=row.id,
                 ip=ctx.ip, user_agent=ctx.user_agent, details={"conversation_id": str(row.id)})
    db.commit()
    db.refresh(row)
    return row


def get_conversation_messages(db: Session, investigation_id: uuid.UUID, conversation_id: uuid.UUID):
    conversation = _get_conversation(db, investigation_id, conversation_id)
    messages = list(db.scalars(
        select(AiMessage).where(AiMessage.conversation_id == conversation.id)
        .order_by(AiMessage.created_at, AiMessage.id).limit(300)
    ))
    result = []
    for message in messages:
        row = {"id": message.id, "role": message.role.value, "content": message.content,
               "mode": message.mode, "created_at": message.created_at}
        if message.role == AiMessageRole.assistant:
            row.update({
                "sections": message.structured or {}, "citations": message.citations or [],
                "validation": message.validation or {}, "disclaimer": DISCLAIMER,
            })
        result.append(row)
    return conversation, result


def process_message(db: Session, access: InvestigationAccess, conversation_id: uuid.UUID,
                    question: str, ctx: RequestContext) -> dict[str, Any]:
    investigation_id = access.investigation.id
    conversation = _get_conversation(db, investigation_id, conversation_id, lock=True)

    deterministic = _deterministic_answer(db, investigation_id, question)
    provider = _configured_provider()
    provider_failed = False
    if deterministic is not None:
        raw, records, retrieval = deterministic
        mode, provider_name, model_name = "deterministic", None, None
        retrieval = {"query": question[:2000], "filters": {"investigation_id": str(investigation_id)},
                     "records": [{"ref": r["ref"], "record_type": r["record_type"],
                                  "record_id": str(r["record_id"])} for r in records], **retrieval}
    else:
        records = search_records(db, investigation_id, question, limit=12)
        retrieval = trace_for(question, records)
        if provider:
            try:
                response = provider.generate(SYSTEM_PROMPT, user_prompt(question, records))
                raw = _provider_json(response)
                mode, provider_name, model_name = "llm", provider.name, provider.model
            except ProviderError:
                provider_failed = True
                raw = {}
                mode, provider_name, model_name = "search_only", None, None
        else:
            raw = {}
            mode, provider_name, model_name = "search_only", None, None
        if mode == "search_only":
            content, raw = _search_only_result(records, provider_failed)
    if mode != "search_only":
        content = ""
    sections, citations, validation = validate_sections(raw, records)
    if mode != "search_only":
        content = render_sections(sections)
    turn_time = db.scalar(select(func.clock_timestamp()))
    user_message = AiMessage(
        conversation_id=conversation.id, role=AiMessageRole.user, content=question,
        created_at=turn_time,
    )
    assistant_message = AiMessage(
        conversation_id=conversation.id, role=AiMessageRole.assistant, content=content,
        mode=mode, structured=sections.model_dump(mode="json"), citations=citations,
        retrieval=retrieval, validation=validation, provider=provider_name, model=model_name,
        created_at=turn_time + timedelta(microseconds=1),
    )
    if not conversation.title:
        conversation.title = " ".join(question.split())[:100]
    db.add_all([user_message, assistant_message])
    db.flush()
    append_audit(db, scope=investigation_scope(investigation_id), action="assistant.message.create",
                 actor_id=access.user.id, target_type="ai_message", target_id=assistant_message.id,
                 ip=ctx.ip, user_agent=ctx.user_agent,
                 details={"conversation_id": str(conversation.id), "mode": mode,
                          "citations": len(citations)})
    db.commit()
    db.refresh(assistant_message)
    return {
        "id": assistant_message.id, "mode": mode, "content": assistant_message.content,
        "sections": sections, "citations": citations, "validation": validation,
        "disclaimer": DISCLAIMER, "created_at": assistant_message.created_at,
    }


def search_only(db: Session, investigation_id: uuid.UUID, query: str, *, evidence_id=None,
                category=None, record_types=None, limit=10) -> dict[str, Any]:
    records = search_records(db, investigation_id, query, limit=limit, evidence_id=evidence_id,
                             category=category, record_types=record_types)
    return {"query": query, "items": records, "disclaimer": DISCLAIMER}
