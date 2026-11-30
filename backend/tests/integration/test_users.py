from tests.helpers import API


def test_update_own_profile(new_user):
    a = new_user("p@example.com", "Old Name")
    r = a.patch(f"{API}/users/me", json={"display_name": "New Name"})
    assert r.status_code == 200 and r.json()["display_name"] == "New Name"
    assert a.patch(f"{API}/users/me", json={"display_name": "x"}).status_code == 422
    assert a.patch(f"{API}/users/me", json={"is_active": False}).status_code == 422  # extra field


def test_user_list_is_admin_only(new_user):
    inv = new_user("inv@example.com")
    admin = new_user("adm@example.com", admin=True)
    assert inv.get(f"{API}/users").status_code == 403
    r = admin.get(f"{API}/users")
    assert r.status_code == 200 and r.json()["total"] >= 2


def test_admin_cannot_remove_last_administrator(new_user):
    admin = new_user("only-admin@example.com", admin=True)
    r = admin.patch(f"{API}/users/{admin.id}", json={"role": "investigator"})
    assert r.status_code == 409
    r = admin.patch(f"{API}/users/{admin.id}", json={"is_active": False})
    assert r.status_code == 409


def test_admin_can_demote_when_another_admin_exists(new_user):
    a1 = new_user("a1@example.com", admin=True)
    a2 = new_user("a2@example.com", admin=True)
    r = a1.patch(f"{API}/users/{a2.id}", json={"role": "investigator"})
    assert r.status_code == 200 and r.json()["roles"] == ["investigator"]


def test_user_search_min_length_and_public_fields(new_user):
    a = new_user("searcher@example.com")
    new_user("zelda.findable@example.com", "Zelda Findable")
    assert a.get(f"{API}/users/search", params={"q": "ze"}).status_code == 422
    r = a.get(f"{API}/users/search", params={"q": "findable"})
    assert r.status_code == 200 and len(r.json()) == 1
    assert set(r.json()[0].keys()) == {"id", "display_name", "email"}


def test_non_admin_cannot_patch_other_users(new_user):
    a = new_user("a@example.com")
    b = new_user("b@example.com")
    assert a.patch(f"{API}/users/{b.id}", json={"is_active": False}).status_code == 403