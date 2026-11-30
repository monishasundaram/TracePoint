from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

from app.models import User

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


class RegisterRequest(BaseModel):
    email: EmailStr
    display_name: DisplayName
    password: str = Field(min_length=1, max_length=128)  # real policy is enforced in the service


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    roles: list[str]
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None

    @classmethod
    def from_user(cls, u: User) -> "UserOut":
        return cls(
            id=u.id, email=u.email, display_name=u.display_name, roles=u.role_names,
            is_active=u.is_active, created_at=u.created_at, last_login_at=u.last_login_at,
        )


class UserPublic(BaseModel):
    id: uuid.UUID
    display_name: str
    email: str

    @classmethod
    def from_user(cls, u: User) -> "UserPublic":
        return cls(id=u.id, display_name=u.display_name, email=u.email)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: DisplayName


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class AdminUserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_active: bool | None = None
    role: Literal["administrator", "investigator"] | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> "AdminUserUpdate":
        if self.is_active is None and self.role is None:
            raise ValueError("provide is_active and/or role")
        return self