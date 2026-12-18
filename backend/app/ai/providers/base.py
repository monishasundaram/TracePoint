from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ProviderError(RuntimeError):
    pass


class AssistantProvider(Protocol):
    name: str
    model: str

    def generate(self, system: str, user: str) -> str: ...


@dataclass(frozen=True)
class ProviderSettings:
    provider: str
    api_key: str
    model: str
    base_url: str | None = None
    timeout_seconds: float = 30.0
