from app.core.config import Settings
from app.services.assistant_service import assistant_status


def test_missing_api_key_uses_search_only_without_disclosing_secrets():
    settings = Settings(
        database_url="postgresql+psycopg://tracepoint:tracepoint_test@localhost/tracepoint_test",
        secret_key="test-secret-key-0123456789abcdef",
        assistant_provider="anthropic",
        anthropic_api_key=None,
    )
    assert assistant_status(settings) == {"provider": "none", "configured": False, "mode": "search_only"}
