import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.ratelimit import limiter
from app.services.worker import start_worker_thread

logger = logging.getLogger("tracepoint.http")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9\-]{8,64}$")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        handle = None
        if settings.worker_mode == "inline" and settings.environment != "test":
            handle = start_worker_thread()
        try:
            yield
        finally:
            if handle is not None:
                handle.stop()

    app = FastAPI(
        title="TRACEPOINT API",
        version="0.3.0",
        description="AI-powered digital forensics & investigation intelligence platform. "
        "Use POST /api/v1/auth/login, copy the access_token, then click Authorize.",
        lifespan=lifespan,
    )
    app.state.limiter = limiter
    register_exception_handlers(app)

    async def _rate_limited(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"error": {
                "code": "RATE_LIMITED", "message": "Too many requests. Slow down and retry.",
                "details": [], "request_id": getattr(request.state, "request_id", None),
            }},
            headers={"Retry-After": "60"},
        )

    app.add_exception_handler(RateLimitExceeded, _rate_limited)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id", "")
        if not _REQUEST_ID_RE.fullmatch(rid):
            rid = uuid.uuid4().hex
        request.state.request_id = rid
        started = time.perf_counter()

        response = None
        if request.method == "POST" and request.url.path.endswith("/evidence"):
            declared = request.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > settings.max_request_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={"error": {
                        "code": "FILE_TOO_LARGE",
                        "message": "The upload is larger than this server accepts in one request.",
                        "details": [], "request_id": rid,
                    }},
                )
        if response is None:
            response = await call_next(request)

        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        logger.info(
            "request",
            extra={
                "request_id": rid, "method": request.method, "path": request.url.path,
                "status": response.status_code,
                "ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return response

    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()