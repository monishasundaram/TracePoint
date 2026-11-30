from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any

import jwt

from app.core.config import get_settings
from app.core.errors import unauthenticated
from app.utils.hashing import sha256_hex
from app.utils.time import utcnow

ALGORITHM = "HS256"


def create_access_token(user_id: uuid.UUID, roles: list[str]) -> tuple[str, int]:
    """Returns (token, expires_in_seconds). Roles in the token are display hints only;
    authorisation always re-reads the user from the database."""
    settings = get_settings()
    now = utcnow()
    expires = now + timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": str(user_id),
        "roles": roles,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)
    return token, settings.access_token_minutes * 60


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError:
        raise unauthenticated("Access token expired", code="TOKEN_EXPIRED")
    except jwt.PyJWTError:
        raise unauthenticated("Invalid access token")
    if claims.get("type") != "access":
        raise unauthenticated("Invalid access token")
    return claims


def new_refresh_token() -> tuple[str, str]:
    """Returns (raw_token_for_cookie, sha256_hash_for_database)."""
    raw = secrets.token_urlsafe(48)
    return raw, sha256_hex(raw.encode("utf-8"))


def hash_refresh_token(raw: str) -> str:
    return sha256_hex(raw.encode("utf-8"))