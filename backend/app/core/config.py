from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "TRACEPOINT"
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str
    secret_key: str = Field(min_length=32)

    access_token_minutes: int = Field(15, ge=1, le=120)
    refresh_token_days: int = Field(7, ge=1, le=60)

    cors_origins: str = "http://localhost:3000"
    allow_bootstrap_admin: bool = False
    login_max_failures: int = Field(5, ge=3, le=20)
    login_lock_minutes: int = Field(15, ge=1, le=1440)

    storage_root: str = "../storage"
    max_upload_mb: int = Field(50, ge=1, le=500)
    max_files_per_request: int = Field(10, ge=1, le=50)
    worker_mode: Literal["inline", "off"] = "inline"
    worker_poll_seconds: float = Field(2.0, ge=0.2, le=60)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_request_bytes(self) -> int:
        return self.max_upload_bytes * self.max_files_per_request + 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def cookie_secure(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def _reject_placeholder_secret_in_production(self) -> "Settings":
        if self.environment == "production" and "change-me" in self.secret_key.lower():
            raise ValueError("SECRET_KEY must be replaced with a random value in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()