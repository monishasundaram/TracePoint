import uuid

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.context import RequestContext, get_request_context
from app.core.db import get_db
from app.core.pagination import Page, PageParams
from app.core.ratelimit import limiter
from app.models import User
from app.schemas.user import (
    AdminUserUpdate, PasswordChange, ProfileUpdate, UserOut, UserPublic,
)
from app.security.permissions import get_current_user, require_admin
from app.services import user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
def get_me(user: User = Depends(get_current_user)):
    return UserOut.from_user(user)


@router.patch("/me", response_model=UserOut)
def update_me(
    body: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return UserOut.from_user(user_service.update_profile(db, user, body.display_name, ctx))


@router.post("/me/password", status_code=204)
@limiter.limit("5/minute")
def change_password(
    request: Request,
    body: PasswordChange,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    """Revokes every refresh token of the user: all sessions must sign in again."""
    user_service.change_password(db, user, body.current_password, body.new_password, ctx)
    return Response(status_code=204)


@router.get("/search", response_model=list[UserPublic])
def search_users(
    q: str = Query(..., min_length=3, max_length=100),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Member picker: active users only, public fields only, max 10 results."""
    return [UserPublic.from_user(u) for u in user_service.search_users(db, q)]


@router.get("", response_model=Page[UserOut])
def list_users(
    params: PageParams = Depends(),
    q: str | None = Query(None, max_length=100),
    role: str | None = Query(None, pattern="^(administrator|investigator)$"),
    is_active: bool | None = None,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    users, total = user_service.list_users(db, params, q=q, role=role, is_active=is_active)
    return Page[UserOut](
        items=[UserOut.from_user(u) for u in users], total=total,
        page=params.page, page_size=params.page_size,
    )


@router.patch("/{user_id}", response_model=UserOut)
def admin_update_user(
    user_id: uuid.UUID,
    body: AdminUserUpdate,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
    ctx: RequestContext = Depends(get_request_context),
):
    return UserOut.from_user(user_service.admin_update_user(db, actor, user_id, body, ctx))