import os
from pathlib import Path

# Must run before any `app` import: settings are read at import time.
TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://tracepoint:tracepoint_dev_password@localhost:5432/tracepoint_test",
)
if not TEST_DB_URL.rsplit("/", 1)[-1].endswith("_test"):
    raise RuntimeError("Refusing to run tests: database name must end with '_test'")
os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ.setdefault("SECRET_KEY", "test-secret-key-0123456789abcdef0123456789abcdef")

import tempfile  # noqa: E402

os.environ["STORAGE_ROOT"] = tempfile.mkdtemp(prefix="tracepoint_test_storage_") 
os.environ["WORKER_MODE"] = "off"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.db import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ROLE_ADMINISTRATOR, Role, User  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402
from tests.helpers import API, PASSWORD, Actor  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session", autouse=True)
def _migrated_database():
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture
def db_session():
    """Every test runs inside one outer transaction that is rolled back at the end.
    Service-level commits become SAVEPOINT releases."""
    connection = engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection, join_transaction_mode="create_savepoint",
        autoflush=False, expire_on_commit=False,
    )
    yield session
    session.close()
    outer.rollback()
    connection.close()


@pytest.fixture
def make_client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    clients: list[TestClient] = []

    def _make() -> TestClient:
        c = TestClient(app)
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.close()
    app.dependency_overrides.clear()


@pytest.fixture
def new_user(make_client, db_session):
    def _new(email: str, name: str = "Test User", admin: bool = False) -> Actor:
        client = make_client()
        if admin:
            role = db_session.scalar(select(Role).where(Role.name == ROLE_ADMINISTRATOR))
            user = User(email=email, display_name=name, password_hash=hash_password(PASSWORD))
            user.roles = [role]
            db_session.add(user)
            db_session.commit()
        else:
            r = client.post(f"{API}/auth/register",
                            json={"email": email, "display_name": name, "password": PASSWORD})
            assert r.status_code == 201, r.text
        r = client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        body = r.json()
        return Actor(client, {"Authorization": f"Bearer {body['access_token']}"},
                     body["user"]["id"], email)

    return _new