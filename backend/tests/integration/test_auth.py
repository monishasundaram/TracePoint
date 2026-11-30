from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import get_settings
from tests.helpers import API, PASSWORD


def _register(client, email="alice@example.com", password=PASSWORD, name="Alice"):
    return client.post(f"{API}/auth/register",
                       json={"email": email, "display_name": name, "password": password})


def test_register_success_hides_secrets(make_client):
    r = _register(make_client())
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "alice@example.com" and body["roles"] == ["investigator"]
    assert "password" not in r.text and "hash" not in r.text.lower()


def test_register_duplicate_email_case_insensitive(make_client):
    c = make_client()
    assert _register(c, "dup@example.com").status_code == 201
    r = _register(c, "DUP@example.com")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"


def test_register_weak_password_rejected_without_echo(make_client):
    r = _register(make_client(), password="password123")
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert any(d["field"] == "password" for d in err["details"])
    assert "password123" not in r.text


def test_register_invalid_email(make_client):
    r = _register(make_client(), email="not-an-email")
    assert r.status_code == 422


def test_login_success_sets_httponly_cookie(make_client):
    c = make_client()
    _register(c)
    r = c.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    assert r.status_code == 200
    assert r.json()["token_type"] == "bearer" and r.json()["expires_in"] > 0
    cookie = r.headers["set-cookie"].lower()
    assert "tp_refresh=" in cookie and "httponly" in cookie
    assert "samesite=strict" in cookie and "path=/api/v1/auth" in cookie


def test_login_failures_are_indistinguishable(make_client):
    c = make_client()
    _register(c)
    wrong = c.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": "Wrong-Password-1"})
    unknown = c.post(f"{API}/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_account_locks_after_repeated_failures(make_client):
    c = make_client()
    _register(c)
    for _ in range(get_settings().login_max_failures):
        c.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": "Wrong-Password-1"})
    r = c.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    assert r.status_code == 429 and r.json()["error"]["code"] == "ACCOUNT_LOCKED"
    assert "retry-after" in r.headers


def test_protected_route_requires_valid_token(make_client, new_user):
    c = make_client()
    assert c.get(f"{API}/users/me").status_code == 401
    assert c.get(f"{API}/users/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    a = new_user("tok@example.com")
    assert a.get(f"{API}/users/me").status_code == 200


def test_expired_token_rejected(make_client, new_user):
    a = new_user("exp@example.com")
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": a.id, "type": "access", "iat": int((now - timedelta(hours=1)).timestamp()),
         "exp": int((now - timedelta(minutes=1)).timestamp())},
        get_settings().secret_key, algorithm="HS256",
    )
    r = a.client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_token_signed_with_other_key_rejected(make_client, new_user):
    a = new_user("forged@example.com")
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": a.id, "type": "access", "iat": int(now.timestamp()),
         "exp": int((now + timedelta(minutes=5)).timestamp())},
        "x" * 40, algorithm="HS256",
    )
    assert a.client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_refresh_rotates_and_reuse_revokes_family(make_client):
    c1 = make_client()
    _register(c1)
    login = c1.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    old_cookie = login.cookies.get("tp_refresh")
    assert old_cookie

    r = c1.post(f"{API}/auth/refresh")
    assert r.status_code == 200 and r.json()["access_token"]

    # Replaying the already-rotated token (as a thief would) must fail ...
    c2 = make_client()
    replay = c2.post(f"{API}/auth/refresh", headers={"Cookie": f"tp_refresh={old_cookie}"})
    assert replay.status_code == 401
    # ... and must also kill the legitimate, newer token of the same family.
    assert c1.post(f"{API}/auth/refresh").status_code == 401


def test_refresh_without_cookie(make_client):
    r = make_client().post(f"{API}/auth/refresh")
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"


def test_logout_revokes_refresh_token(make_client):
    c = make_client()
    _register(c)
    login = c.post(f"{API}/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    cookie = login.cookies.get("tp_refresh")
    assert c.post(f"{API}/auth/logout").status_code == 204
    r = make_client().post(f"{API}/auth/refresh", headers={"Cookie": f"tp_refresh={cookie}"})
    assert r.status_code == 401


def test_change_password_flow(make_client, new_user):
    a = new_user("pw@example.com")
    new_pw = "Another-Strong-Pass-77"
    bad = a.post(f"{API}/users/me/password",
                 json={"current_password": "nope-nope-nope-1", "new_password": new_pw})
    assert bad.status_code == 400
    ok = a.post(f"{API}/users/me/password", json={"current_password": PASSWORD, "new_password": new_pw})
    assert ok.status_code == 204
    c = make_client()
    assert c.post(f"{API}/auth/login", json={"email": "pw@example.com", "password": PASSWORD}).status_code == 401
    assert c.post(f"{API}/auth/login", json={"email": "pw@example.com", "password": new_pw}).status_code == 200
    # old session's refresh token no longer works
    assert a.client.post(f"{API}/auth/refresh").status_code == 401


def test_deactivated_user_loses_access(new_user):
    admin = new_user("root@example.com", admin=True)
    victim = new_user("victim@example.com")
    assert victim.get(f"{API}/users/me").status_code == 200
    r = admin.patch(f"{API}/users/{victim.id}", json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert victim.get(f"{API}/users/me").status_code == 401