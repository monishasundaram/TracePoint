import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import PageParams
from app.models import EntityType, NodeType, RelationBasis, RelationStatus, RelationType
from app.schemas.graph import (
    CorrelationOut, EntityCreateIn, EntityOut, EntityPage, GraphAnalysisOut, GraphExpandOut,
    GraphNodeDetailOut, GraphOut, ManualRelationshipIn, RelationshipOut, RelationshipReviewIn,
)
from app.security.permissions import InvestigationAccess, require_membership
from app.services import graph_service as svc

router = APIRouter(prefix="/investigations/{investigation_id}", tags=["graph"])
Member = Depends(require_membership())


@router.get("/graph", response_model=GraphOut)
def get_graph(
    node_type: list[NodeType] = Query(default=[]),
    basis: list[RelationBasis] = Query(default=[]),
    relation_type: list[RelationType] = Query(default=[]),
    q: str | None = Query(None, max_length=200),
    include_rejected: bool = False,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    return svc.get_graph(
        db, access.investigation.id, node_types=node_type, bases=basis,
        relation_types=relation_type, q=q, include_rejected=include_rejected,
    )


@router.get("/graph/nodes/{node_type}/{node_id}", response_model=GraphNodeDetailOut)
def get_node_detail(
    node_type: NodeType,
    node_id: uuid.UUID,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    return svc.get_node_detail(db, access.investigation.id, node_type, node_id)


@router.get("/graph/expand", response_model=GraphExpandOut)
def expand_graph(
    node: str = Query(..., min_length=3, max_length=100),
    hops: int = Query(1, ge=1, le=3),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    return svc.expand_graph(db, access.investigation.id, node, hops)


@router.get("/graph/analysis", response_model=GraphAnalysisOut)
def graph_analysis(
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    return svc.graph_analysis(db, access.investigation.id)


@router.post("/graph/correlate", response_model=CorrelationOut)
def correlate(
    window_seconds: int = Query(120, ge=1, le=3600),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return svc.correlate(db, access, ctx, window_seconds=window_seconds)


@router.post("/relationships", response_model=RelationshipOut, status_code=201)
def create_relationship(
    body: ManualRelationshipIn,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    row = svc.create_relationship(db, access, body, ctx)
    return RelationshipOut.from_row(row)


@router.patch("/relationships/{relationship_id}", response_model=RelationshipOut)
def review_relationship(
    relationship_id: uuid.UUID,
    body: RelationshipReviewIn,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    row = svc.review_relationship(db, access, relationship_id, RelationStatus(body.status), ctx)
    return RelationshipOut.from_row(row)


@router.post("/entities", response_model=EntityOut, status_code=201)
def create_entity(
    body: EntityCreateIn,
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return EntityOut.from_row(svc.create_entity(db, access, body, ctx))


@router.get("/entities", response_model=EntityPage)
def list_entities(
    params: PageParams = Depends(),
    entity_type: EntityType | None = None,
    q: str | None = Query(None, max_length=200),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
):
    rows, total = svc.list_entities(
        db, access.investigation.id, params, entity_type=entity_type, q=q
    )
    return EntityPage(
        items=[EntityOut.from_row(entity) for entity in rows], total=total,
        page=params.page, page_size=params.page_size,
    )


@router.get("/graph/export", response_model=None)
def export_graph(
    format: str = Query("json", pattern="^(json|graphml)$"),
    access: InvestigationAccess = Member,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    content, media_type, filename = svc.export_graph(db, access, format, ctx)
    return Response(
        content=content, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
