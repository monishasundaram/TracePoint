from fastapi import APIRouter

from app.api.v1 import (
    admin, analysis, assistant, auth, dashboard, evidence, findings, graph, health,
    investigations, reports, timeline, users,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(dashboard.router)
api_router.include_router(users.router)
api_router.include_router(investigations.router)
api_router.include_router(evidence.router)
api_router.include_router(analysis.router)
api_router.include_router(timeline.router)
api_router.include_router(graph.router)
api_router.include_router(assistant.router)
api_router.include_router(findings.router)
api_router.include_router(reports.router)
api_router.include_router(admin.router)
