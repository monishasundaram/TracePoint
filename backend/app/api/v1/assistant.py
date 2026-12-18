from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.ratelimit import limiter
from app.models import User
from app.schemas.assistant import (
    AssistantMessageOut, AssistantStatusOut, ConversationCreate, ConversationDetailOut,
    ConversationListOut, ConversationOut, MessageCreate, ReportDraftOut, SearchCreate, SearchOut,
)
from app.security.permissions import InvestigationAccess, get_current_user, require_membership
from app.services import assistant_service as svc

router = APIRouter(tags=["assistant"])
Member = Depends(require_membership())


def _conversation_out(row) -> ConversationOut:
    return ConversationOut(id=row.id, investigation_id=row.investigation_id, user_id=row.user_id,
                           title=row.title, created_at=row.created_at)


@router.get("/assistant/status", response_model=AssistantStatusOut)
def assistant_status(user: User = Depends(get_current_user)):
    return svc.assistant_status()


@router.get("/investigations/{investigation_id}/assistant/conversations", response_model=ConversationListOut)
def list_conversations(access: InvestigationAccess = Member, db: Session = Depends(get_db)):
    return {"items": [_conversation_out(row) for row in svc.list_conversations(db, access.investigation.id)]}


@router.post("/investigations/{investigation_id}/assistant/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(body: ConversationCreate, access: InvestigationAccess = Member,
                        db: Session = Depends(get_db), ctx: RequestContext = Depends(get_request_context)):
    return _conversation_out(svc.create_conversation(db, access, body.title, ctx))


@router.get("/investigations/{investigation_id}/assistant/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(conversation_id: uuid.UUID, access: InvestigationAccess = Member,
                     db: Session = Depends(get_db)):
    row, messages = svc.get_conversation_messages(db, access.investigation.id, conversation_id)
    return {**_conversation_out(row).model_dump(), "messages": messages}


@router.post("/investigations/{investigation_id}/assistant/conversations/{conversation_id}/messages", response_model=AssistantMessageOut)
@limiter.limit("12/minute")
def send_message(request: Request, conversation_id: uuid.UUID, body: MessageCreate,
                 access: InvestigationAccess = Member, db: Session = Depends(get_db),
                 ctx: RequestContext = Depends(get_request_context)):
    return svc.process_message(db, access, conversation_id, body.content, ctx)


@router.post("/investigations/{investigation_id}/assistant/search", response_model=SearchOut)
@limiter.limit("30/minute")
def search(request: Request, body: SearchCreate, access: InvestigationAccess = Member,
           db: Session = Depends(get_db)):
    return svc.search_only(db, access.investigation.id, body.query, evidence_id=body.evidence_id,
                           category=body.category, record_types=body.record_types, limit=body.limit)


@router.post("/investigations/{investigation_id}/assistant/report-draft", response_model=ReportDraftOut)
@limiter.limit("6/minute")
def report_draft(request: Request, access: InvestigationAccess = Member,
                 db: Session = Depends(get_db), ctx: RequestContext = Depends(get_request_context)):
    title = "Preliminary narrative draft"
    conversation = svc.create_conversation(db, access, title, ctx)
    question = (
        "Prepare a preliminary, neutral narrative summary of available investigation records and "
        "timeline events. Separate recorded facts from tentative observations, cite every source, "
        "and explicitly identify insufficient evidence. Do not make culpability claims."
    )
    answer = svc.process_message(db, access, conversation.id, question, ctx)
    return {**answer, "conversation_id": conversation.id, "title": title}
