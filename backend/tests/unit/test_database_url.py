from app.core.config import normalize_database_url


def test_provider_postgres_schemes_use_psycopg_v3():
    assert normalize_database_url("postgres://user:pass@host/db") == "postgresql+psycopg://user:pass@host/db"
    assert normalize_database_url("postgresql://user:pass@host/db") == "postgresql+psycopg://user:pass@host/db"


def test_explicit_driver_scheme_is_preserved():
    value = "postgresql+psycopg://user:pass@host/db"
    assert normalize_database_url(value) == value
