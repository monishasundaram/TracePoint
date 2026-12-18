from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.ai.providers.base import ProviderError, ProviderSettings


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: ProviderSettings):
        self.settings = settings
        self.model = settings.model

    def generate(self, system: str, user: str) -> str:
        body = json.dumps({
            "model": self.model, "max_tokens": 1800, "system": system,
            "messages": [{"role": "user", "content": user}],
        }).encode("utf-8")
        request = Request(
            (self.settings.base_url or "https://api.anthropic.com") + "/v1/messages",
            data=body, method="POST",
            headers={"x-api-key": self.settings.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.settings.timeout_seconds) as response:
                data = json.loads(response.read(2_000_000))
            texts = [part.get("text", "") for part in data.get("content", []) if part.get("type") == "text"]
            if not texts:
                raise ProviderError("Assistant provider returned no text")
            return "\n".join(texts)
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError) as exc:
            raise ProviderError("Assistant provider request failed") from exc
