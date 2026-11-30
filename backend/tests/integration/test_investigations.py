import re

from tests.helpers import API


def _create(actor, title="Laptop theft case", **extra):
    r = actor.post(f"{API}/investigations", json={"title": title, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_create_assigns_case_number_and_lead(new_user):
    a = new_user("lead@example.com")
    inv = _create(a, description="Initial intake", tags=["Laptop", " laptop ", "Theft"])
    assert re.fullmatch(r"INV-\d{4}-\d{4,}", inv["case_number"])
    assert inv["my_role"] == "lead" and inv["status"] == "open"
    assert inv["tags"] == ["laptop", "theft"]  # normalised and de-duplicated
    detail = a.get(f"{API}/investigations/{inv['id']}").json()
    assert detail["member_count"] == 1


def test_create_validation(new_user):
    a = new_user("v@example.com")
    assert a.post(f"{API}/investigations", json={"title": "ab"}).status_code == 422
    assert a.post(f"{API}/investigations", json={"title": "ok title", "tags": ["x" * 41]}).status_code == 422


def test_list_shows_only_own_investigations(new_user):
    a, b = new_user("a@example.com"), new_user("b@example.com")
    ia = _create(a, "Alpha case")
    _create(b, "Bravo case")
    items = a.get(f"{API}/investigations").json()["items"]
    assert [i["id"] for i in items] == [ia["id"]]


def test_list_filters_and_pagination(new_user):
    a = new_user("f@example.com")
    _create(a, "Laptop theft case", tags=["hardware"])
    _create(a, "Server log analysis", tags=["logs"])
    _create(a, "Phishing campaign review")
    assert a.get(f"{API}/investigations", params={"q": "laptop"}).json()["total"] == 1
    assert a.get(f"{API}/investigations", params={"q": "lap"}).json()["total"] == 1  # title substring
    assert a.get(f"{API}/investigations", params={"tag": "logs"}).json()["total"] == 1
    assert a.get(f"{API}/investigations", params={"status": "closed"}).json()["total"] == 0
    page = a.get(f"{API}/investigations", params={"page_size": 2, "page": 2}).json()
    assert page["total"] == 3 and len(page["items"]) == 1


def test_non_member_gets_404_not_403(new_user):
    a, b = new_user("owner@example.com"), new_user("outsider@example.com")
    inv = _create(a)
    url = f"{API}/investigations/{inv['id']}"
    assert b.get(url).status_code == 404
    assert b.patch(url, json={"title": "hijacked"}).status_code == 404
    assert b.get(f"{url}/members").status_code == 404
    assert b.get(f"{url}/notes").status_code == 404
    assert b.get(f"{url}/history").status_code == 404
    assert b.delete(url).status_code == 404


def test_admin_has_no_automatic_access(new_user):
    a = new_user("owner2@example.com")
    admin = new_user("admin2@example.com", admin=True)
    inv = _create(a)
    assert admin.get(f"{API}/investigations/{inv['id']}").status_code == 404


def test_member_cannot_modify_but_lead_can(new_user):
    lead, member = new_user("l@example.com"), new_user("m@example.com")
    inv = _create(lead)
    url = f"{API}/investigations/{inv['id']}"
    assert lead.post(f"{url}/members", json={"user_id": member.id}).status_code == 201
    assert member.get(url).status_code == 200
    assert member.patch(url, json={"title": "Renamed by member"}).status_code == 403
    assert member.post(f"{url}/members", json={"user_id": lead.id}).status_code == 403
    r = lead.patch(url, json={"title": "Renamed by lead", "status": "active"})
    assert r.status_code == 200 and r.json()["title"] == "Renamed by lead"


def test_member_management_rules(new_user):
    lead, other = new_user("lead3@example.com"), new_user("other3@example.com")
    inv = _create(lead)
    url = f"{API}/investigations/{inv['id']}"
    assert lead.post(f"{url}/members", json={"user_id": other.id}).status_code == 201
    assert lead.post(f"{url}/members", json={"user_id": other.id}).status_code == 409
    # last lead cannot be removed or demoted
    assert lead.delete(f"{url}/members/{lead.id}").status_code == 409
    assert lead.patch(f"{url}/members/{lead.id}", json={"member_role": "member"}).status_code == 409
    # after promoting another lead, the original may step down
    assert lead.patch(f"{url}/members/{other.id}", json={"member_role": "lead"}).status_code == 200
    assert lead.patch(f"{url}/members/{lead.id}", json={"member_role": "member"}).status_code == 200
    assert lead.get(url).status_code == 200  # still a member


def test_archive_unarchive_and_delete_rules(new_user):
    a = new_user("arch@example.com")
    inv = _create(a)
    url = f"{API}/investigations/{inv['id']}"
    assert a.delete(url).status_code == 409  # open investigations cannot be deleted
    assert a.patch(url, json={"status": "archived"}).status_code == 422
    r = a.post(f"{url}/archive")
    assert r.status_code == 200 and r.json()["status"] == "archived"
    assert a.post(f"{url}/archive").status_code == 409
    assert a.patch(url, json={"title": "blocked while archived"}).status_code == 409
    assert a.post(f"{url}/notes", json={"body": "blocked"}).status_code == 409
    r = a.post(f"{url}/unarchive")
    assert r.status_code == 200 and r.json()["status"] == "closed"
    assert a.delete(url).status_code == 204
    assert a.get(url).status_code == 404
    assert a.get(f"{API}/investigations").json()["total"] == 0


def test_notes_crud_and_permissions(new_user):
    lead, member, outsider = new_user("nl@example.com"), new_user("nm@example.com"), new_user("no@example.com")
    inv = _create(lead)
    url = f"{API}/investigations/{inv['id']}"
    lead.post(f"{url}/members", json={"user_id": member.id})

    r = member.post(f"{url}/notes", json={"body": "Seized laptop at 09:00"})
    assert r.status_code == 201 and r.json()["author_name"] == "Test User"
    nid = r.json()["id"]

    lead_note = lead.post(f"{url}/notes", json={"body": "Pinned lead note", "pinned": True}).json()
    items = member.get(f"{url}/notes").json()["items"]
    assert items[0]["id"] == lead_note["id"]  # pinned first

    assert member.patch(f"{url}/notes/{lead_note['id']}", json={"body": "tampered"}).status_code == 403
    assert member.patch(f"{url}/notes/{nid}", json={"body": "Seized laptop at 09:05"}).status_code == 200
    assert lead.patch(f"{url}/notes/{nid}", json={"pinned": True}).status_code == 200  # lead may edit any

    assert outsider.get(f"{url}/notes").status_code == 404
    assert member.delete(f"{url}/notes/{nid}").status_code == 204
    assert member.delete(f"{url}/notes/{nid}").status_code == 404


def test_history_records_actions_newest_first(new_user):
    a = new_user("hist@example.com")
    inv = _create(a)
    url = f"{API}/investigations/{inv['id']}"
    a.patch(url, json={"title": "Updated title"})
    a.post(f"{url}/notes", json={"body": "note"})
    items = a.get(f"{url}/history").json()["items"]
    assert [i["action"] for i in items] == ["NOTE_CREATED", "INVESTIGATION_UPDATED", "INVESTIGATION_CREATED"]
    assert [i["seq"] for i in items] == [3, 2, 1]
    assert items[0]["actor_name"] == "Test User"
    assert "note" not in str(items[0]["details"]).replace("body_sha256", "")  # body text is not stored