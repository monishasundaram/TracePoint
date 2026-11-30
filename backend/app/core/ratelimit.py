from __future__ import annotations

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import get_settings

# Disabled under ENVIRONMENT=test so integration tests are not throttled.
limiter = Limiter(key_func=get_remote_address, enabled=get_settings().environment != "test")