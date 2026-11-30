import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.helpers import API


def _make_case(actor):
    inv = actor.post(f"{API}/investigations", json={"title": "Chain test case"}).json()
    url = f"{API}/investigations/{inv['id']}"
    actor.patch(url, json={"title": "Chain test case 2"})
    actor.post(f"{url}/notes", json={"body": "hello"})
    return inv["id"], url


def test_chain_verifies_after_normal_activity(new_user):
    a = new_user("chain@example.com")
    _, url = _make_case(a)
    r = a.post(f"{url}/audit/verify").json()
    assert r["valid"] is True and r["entries_checked"] == 3 and r["head_hash"]


def test_database_blocks_update_delete_truncate(new_user, db_session):
    a = new_user("immutable@example.com")
    _make_case(a)
    for stmt in ("UPDATE audit_logs SET action = 'X'", "DELETE FROM audit_logs", "TRUNCATE audit_logs"):
        with pytest.raises(DBAPIError):
            with db_session.begin_nested():
                db_session.execute(text(stmt))


def test_tampering_is_detected_at_the_modified_entry(new_user, db_session):
    a = new_user("tamper@example.com")
    inv_id, url = _make_case(a)
    # Simulate a privileged operator bypassing the trigger. Rolled back with the test.
    db_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
    db_session.execute(
        text("UPDATE audit_logs SET details = '{\"x\": 1}'::jsonb WHERE scope = :s AND seq = 2"),
        {"s": f"inv:{inv_id}"},
    )
    db_session.expire_all()  # test-only: the shared session still holds the pre-edit objects
    r = a.post(f"{url}/audit/verify").json()
    assert r["valid"] is False and r["first_invalid_seq"] == 2
    assert "changed" in r["reason"]


def test_deleting_a_middle_entry_is_detected(new_user, db_session):
    a = new_user("gap@example.com")
    inv_id, url = _make_case(a)
    db_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
    db_session.execute(text("DELETE FROM audit_logs WHERE scope = :s AND seq = 2"), {"s": f"inv:{inv_id}"})
    db_session.expire_all()
    r = a.post(f"{url}/audit/verify").json()
    assert r["valid"] is False and r["first_invalid_seq"] == 2


def test_system_chain_admin_endpoints(new_user):
    admin = new_user("sysadmin@example.com", admin=True)
    investigator = new_user("plain@example.com")
    assert investigator.get(f"{API}/admin/audit").status_code == 403
    assert investigator.post(f"{API}/admin/audit/verify").status_code == 403
    assert admin.post(f"{API}/admin/audit/verify").json()["valid"] is True
    actions = [e["action"] for e in admin.get(f"{API}/admin/audit").json()["items"]]
    assert "LOGIN_SUCCEEDED" in actions and "USER_REGISTERED" in actions