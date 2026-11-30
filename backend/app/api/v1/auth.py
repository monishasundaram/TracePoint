from fastapi import APIRouter, Cookie, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.errors import unauthenticated
from app.core.ratelimit import limiter
from app.schemas.user import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "tp_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, raw: str) -> None:
    settings = get_settings()
    response.set_cookie(
        REFRESH_COOKIE, raw,
        max_age=settings.refresh_token_days * 86400,
        httponly=True, secure=settings.cookie_secure, samesite="strict", path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, httponly=True,
        secure=get_settings().cookie_secure, samesite="strict",
    )


def _token_response(result: auth_service.AuthResult) -> TokenResponse:
    return TokenResponse(
        access_token=result.access_token, expires_in=result.expires_in,
        user=UserOut.from_user(result.user),
    )


@router.post("/register", response_model=UserOut, status_code=201)
@limiter.limit("10/hour")
def register(
    request: Request,
    body: RegisterRequest,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    user = auth_service.register_user(
        db, email=body.email, display_name=body.display_name, password=body.password, ctx=ctx
    )
    return UserOut.from_user(user)


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
def login(
    request: Request,
    response: Response,
    body: LoginRequest,
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    result = auth_service.login(db, email=body.email, password=body.password, ctx=ctx)
    _set_refresh_cookie(response, result.refresh_token)
    return _token_response(result)


@router.post("/refresh", response_model=TokenResponse)
@limiter.limit("30/minute")
def refresh(
    request: Request,
    response: Response,
    raw_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    if not raw_token:
        raise unauthenticated("Missing refresh token", code="INVALID_REFRESH_TOKEN")
    result = auth_service.refresh_session(db, raw_token=raw_token, ctx=ctx)
    _set_refresh_cookie(response, result.refresh_token)
    return _token_response(result)


@router.post("/logout", status_code=204)
def logout(
    raw_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    """Cookie-based on purpose: logout must still work when the access token has expired."""
    if raw_token:
        auth_service.logout(db, raw_token=raw_token, ctx=ctx)
    response = Response(status_code=204)
    _clear_refresh_cookie(response)
    return response