from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.ai.providers.base import ProviderError, ProviderSettings


class OpenAICompatibleProvider:
    name = "openai_compat"

    def __init__(self, settings: ProviderSettings):
        self.settings = settings
        self.model = settings.model

    def generate(self, system: str, user: str) -> str:
        base = (self.settings.base_url or "https://api.openai.com/v1").rstrip("/")
        body = json.dumps({
            "model": self.model, "temperature": 0.1, "max_tokens": 1800,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }).encode("utf-8")
        request = Request(
            base + "/chat/completions", data=body, method="POST",
            headers={"authorization": f"Bearer {self.settings.api_key}", "content-type": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.settings.timeout_seconds) as response:
                data = json.loads(response.read(2_000_000))
            text = data["choices"][0]["message"]["content"]
            if not isinstance(text, str):
                raise ProviderError("Assistant provider returned an unsupported response")
            return text
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Assistant provider request failed") from exc
