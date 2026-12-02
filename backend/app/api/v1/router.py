from fastapi import APIRouter

from app.api.v1 import admin, analysis, auth, evidence, health, investigations, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(investigations.router)
api_router.include_router(evidence.router)
api_router.include_router(analysis.router)
api_router.include_router(admin.router)