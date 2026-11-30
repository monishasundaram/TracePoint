import hashlib
import os
import stat
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from tests.helpers import API

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
TXT = b"line one\nline two\n"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def storage_dir() -> Path:
    return Path(get_settings().storage_root).resolve()


def blob_path(inv_id: str, digest: str) -> Path:
    return storage_dir() / "originals" / inv_id / digest[:2] / digest


def make_case(actor, title="Evidence test case") -> str:
    r = actor.post(f"{API}/investigations", json={"title": title})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def upload(actor, inv_id, *files, data=None):
    payload = [("files", (name, content, mime)) for name, content, mime in files]
    return actor.post(f"{API}/investigations/{inv_id}/evidence", files=payload, data=data or {})


def upload_one(actor, inv_id, name="notes.txt", content=TXT, mime="text/plain", data=None) -> dict:
    r = upload(actor, inv_id, (name, content, mime), data=data)
    assert r.status_code == 201, r.text
    result = r.json()["results"][0]
    assert result["status"] == "created", r.text
    return result["evidence"]


def test_upload_text_file_end_to_end(new_user):
    a = new_user("up@example.com")
    inv = make_case(a)
    r = upload(a, inv, ("notes.txt", TXT, "text/plain"),
               data={"description": "Seized notes", "tags": "Laptop, notes"})
    assert r.status_code == 201
    body = r.json()
    assert body["created"] == 1 and body["rejected"] == 0
    result = body["results"][0]
    ev = result["evidence"]
    assert result["warnings"] == []
    assert ev["sha256"] == sha(TXT) and ev["size_bytes"] == len(TXT)
    assert ev["evidence_no"] == 1 and ev["display_id"] == "EV-0001"
    assert ev["detected_type"] == "txt" and ev["category"] == "document"
    assert ev["status"] == "queued" and ev["integrity_status"] == "unverified"
    assert ev["tags"] == ["laptop", "notes"] and ev["description"] == "Seized notes"
    assert ev["uploaded_by_name"] == "Test User"
    assert "storage_key" not in r.text
    assert blob_path(inv, sha(TXT)).read_bytes() == TXT


def test_upload_creates_one_queued_analysis_job(new_user, db_session):
    a = new_user("job@example.com")
    inv = make_case(a)
    upload_one(a, inv)
    rows = db_session.execute(text("SELECT kind, status FROM evidence_processing_jobs")).all()
    assert [tuple(r) for r in rows] == [("analyze", "queued")]


def test_each_supported_type_is_detected_and_categorised(new_user):
    a = new_user("types@example.com")
    inv = make_case(a)
    r = upload(
        a, inv,
        ("a.pdf", PDF, "application/pdf"), ("b.png", PNG, "image/png"),
        ("c.csv", b"ts,user\n1,alice\n", "text/csv"), ("d.json", b'[{"a": 1}]', "application/json"),
    )
    assert r.status_code == 201 and r.json()["created"] == 4
    evs = [x["evidence"] for x in r.json()["results"]]
    assert [e["detected_type"] for e in evs] == ["pdf", "png", "csv", "json"]
    assert [e["category"] for e in evs] == ["document", "image", "structured_data", "structured_data"]
    assert [e["evidence_no"] for e in evs] == [1, 2, 3, 4]


def test_partial_success_in_multi_file_upload(new_user):
    a = new_user("partial@example.com")
    inv = make_case(a)
    r = upload(
        a, inv,
        ("ok.csv", b"a,b\n1,2\n", "text/csv"),
        ("bad.txt", b"\x00\x01binary", "text/plain"),
        ("evil.exe", b"MZ\x90\x00", "application/x-msdownload"),
    )
    assert r.status_code == 201
    body = r.json()
    assert body["created"] == 1 and body["rejected"] == 2
    codes = {x["filename"]: x["error"]["code"] for x in body["results"] if x["error"]}
    assert codes == {"bad.txt": "INVALID_TEXT_ENCODING", "evil.exe": "UNSUPPORTED_FILE_TYPE"}
    assert a.get(f"{API}/investigations/{inv}/evidence").json()["total"] == 1


def test_all_rejected_returns_422(new_user):
    a = new_user("rej@example.com")
    inv = make_case(a)
    r = upload(a, inv, ("run.exe", b"MZ\x90\x00", "application/octet-stream"))
    assert r.status_code == 422 and r.json()["created"] == 0
    assert r.json()["results"][0]["error"]["code"] == "UNSUPPORTED_FILE_TYPE"


def test_signature_mismatch_rejected_and_no_temp_files_left(new_user):
    a = new_user("sig@example.com")
    inv = make_case(a)
    r = upload(a, inv, ("fake.png", PDF, "image/png"), ("empty.txt", b"", "text/plain"))
    assert r.status_code == 422
    codes = [x["error"]["code"] for x in r.json()["results"]]
    assert codes == ["FILE_SIGNATURE_MISMATCH", "EMPTY_FILE"]
    assert list((storage_dir() / "tmp").glob("*.part")) == []
    assert not (storage_dir() / "originals" / inv).exists()


def test_file_too_large_rejected(new_user, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    a = new_user("big@example.com")
    inv = make_case(a)
    r = upload(a, inv, ("big.txt", b"a" * (1024 * 1024 + 1), "text/plain"))
    assert r.status_code == 422
    assert r.json()["results"][0]["error"]["code"] == "FILE_TOO_LARGE"
    assert list((storage_dir() / "tmp").glob("*.part")) == []


def test_request_body_cap_returns_413(new_user, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    monkeypatch.setattr(settings, "max_files_per_request", 1)  # cap = 1 MB * 1 + 1 MB = 2 MB
    a = new_user("cap@example.com")
    inv = make_case(a)
    r = upload(a, inv, ("huge.txt", b"a" * (3 * 1024 * 1024), "text/plain"))
    assert r.status_code == 413 and r.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_duplicate_rejected_then_allowed_explicitly(new_user, db_session):
    a = new_user("dup@example.com")
    inv = make_case(a)
    first = upload_one(a, inv, "a.txt", b"same content\n")

    r = upload(a, inv, ("b.txt", b"same content\n", "text/plain"))
    assert r.status_code == 422
    err = r.json()["results"][0]["error"]
    assert err["code"] == "DUPLICATE_EVIDENCE" and "EV-0001" in err["message"]
    assert err["existing_evidence_id"] == first["id"]

    second = upload_one(a, inv, "b.txt", b"same content\n", data={"allow_duplicate": "true"})
    assert second["evidence_no"] == 2 and second["duplicate_of_id"] == first["id"]
    assert second["status"] == "uploaded" and second["sha256"] == first["sha256"]

    blobs = [p for p in (storage_dir() / "originals" / inv).rglob("*") if p.is_file()]
    assert len(blobs) == 1  # shared blob, nothing duplicated on disk
    jobs = db_session.execute(text("SELECT count(*) FROM evidence_processing_jobs")).scalar()
    assert jobs == 1  # the duplicate is not auto-processed


def test_duplicate_detection_is_per_investigation_and_numbering_restarts(new_user):
    a = new_user("scope@example.com")
    inv1, inv2 = make_case(a, "Case one"), make_case(a, "Case two")
    e1 = upload_one(a, inv1, "a.txt", b"shared bytes\n")
    e2 = upload_one(a, inv2, "a.txt", b"shared bytes\n")
    assert e1["evidence_no"] == 1 and e2["evidence_no"] == 1
    assert blob_path(inv1, sha(b"shared bytes\n")).exists() and blob_path(inv2, sha(b"shared bytes\n")).exists()


def test_filename_path_traversal_neutralised(new_user):
    a = new_user("trav@example.com")
    inv = make_case(a)
    ev = upload_one(a, inv, "../../evil.txt", b"hi there\n")
    assert ev["original_filename"] == "evil.txt"
    assert list(storage_dir().rglob("evil.txt")) == []
    assert blob_path(inv, sha(b"hi there\n")).exists()


def test_non_member_gets_404_everywhere(new_user):
    owner, other = new_user("own@example.com"), new_user("other@example.com")
    inv = make_case(owner)
    other_case = make_case(owner, "Second case")
    ev = upload_one(owner, inv)
    eid, base = ev["id"], f"{API}/investigations/{inv}"

    for method, url in [
        ("get", f"{base}/evidence"), ("get", f"{base}/evidence/{eid}"),
        ("get", f"{base}/evidence/{eid}/download"), ("post", f"{base}/evidence/{eid}/verify"),
        ("get", f"{base}/evidence/{eid}/custody"), ("get", f"{base}/custody"),
        ("post", f"{base}/custody/verify"), ("get", f"{base}/integrity"),
    ]:
        assert getattr(other, method)(url).status_code == 404, url
    assert other.patch(f"{base}/evidence/{eid}", json={"description": "x"}).status_code == 404
    assert upload(other, inv, ("a.txt", TXT, "text/plain")).status_code == 404

    # Even the owner cannot reach evidence of case A through case B's URL.
    cross = f"{API}/investigations/{other_case}/evidence/{eid}"
    assert owner.get(cross).status_code == 404
    assert owner.get(f"{cross}/download").status_code == 404


def test_member_can_upload_and_read(new_user):
    lead, member = new_user("lead@example.com"), new_user("member@example.com")
    inv = make_case(lead)
    assert lead.post(f"{API}/investigations/{inv}/members", json={"user_id": member.id}).status_code == 201
    ev = upload_one(member, inv, "m.txt", b"member upload\n")
    assert ev["uploaded_by"] == member.id
    assert lead.get(f"{API}/investigations/{inv}/evidence/{ev['id']}").status_code == 200


def test_download_returns_exact_bytes_safely(new_user):
    a = new_user("dl@example.com")
    inv = make_case(a)
    ev = upload_one(a, inv, "report.pdf", PDF, "application/pdf")
    r = a.get(f"{API}/investigations/{inv}/evidence/{ev['id']}/download")
    assert r.status_code == 200 and r.content == PDF
    assert "attachment" in r.headers["content-disposition"]
    assert r.headers["content-type"].startswith("application/octet-stream")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_custody_records_upload_access_download(new_user):
    a = new_user("cust@example.com", "Casey Custody")
    inv = make_case(a)
    ev = upload_one(a, inv)
    base = f"{API}/investigations/{inv}"
    a.get(f"{base}/evidence/{ev['id']}")
    a.get(f"{base}/evidence/{ev['id']}/download")

    items = a.get(f"{base}/custody").json()["items"]
    assert [i["action"] for i in items] == ["UPLOADED", "ACCESSED", "DOWNLOADED"]
    assert [i["seq"] for i in items] == [1, 2, 3]
    assert items[0]["details"]["sha256"] == sha(TXT)
    assert items[0]["actor_name"] == "Casey Custody" and items[0]["evidence_display_id"] == "EV-0001"
    per_evidence = a.get(f"{base}/evidence/{ev['id']}/custody").json()
    assert per_evidence["total"] == 3
    assert a.get(f"{base}/custody", params={"action": "downloaded"}).json()["total"] == 1


def test_verify_detects_modification_and_missing_file(new_user):
    a = new_user("ver@example.com")
    inv = make_case(a)
    ev = upload_one(a, inv)
    base = f"{API}/investigations/{inv}"
    verify_url = f"{base}/evidence/{ev['id']}/verify"

    ok = a.post(verify_url).json()
    assert ok["result"] == "verified" and ok["actual_sha256"] == ev["sha256"]
    assert a.get(f"{base}/evidence/{ev['id']}").json()["integrity_status"] == "verified"

    path = blob_path(inv, ev["sha256"])
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)  # the original is read-only; simulate outside tampering
    path.write_bytes(TXT + b" tampered")
    bad = a.post(verify_url).json()
    assert bad["result"] == "mismatch" and bad["actual_sha256"] != ev["sha256"]
    assert "does not" in bad["message"]  # states that a mismatch alone proves nothing about cause
    assert a.get(f"{base}/evidence/{ev['id']}").json()["integrity_status"] == "mismatch"

    path.unlink()
    gone = a.post(verify_url).json()
    assert gone["result"] == "missing" and gone["actual_sha256"] is None
    assert a.get(f"{base}/evidence/{ev['id']}/download").status_code == 404

    verified_entries = a.get(f"{base}/custody", params={"action": "HASH_VERIFIED"}).json()["items"]
    assert [e["details"]["result"] for e in verified_entries] == ["verified", "mismatch", "missing"]


def test_custody_chain_verifies_and_detects_tampering(new_user, db_session):
    a = new_user("chain@example.com")
    inv = make_case(a)
    ev = upload_one(a, inv)
    base = f"{API}/investigations/{inv}"
    a.get(f"{base}/evidence/{ev['id']}")
    a.get(f"{base}/evidence/{ev['id']}/download")
    a.post(f"{base}/evidence/{ev['id']}/verify")

    r = a.post(f"{base}/custody/verify").json()
    assert r["valid"] is True and r["entries_checked"] == 4 and r["head_hash"]

    db_session.execute(text("ALTER TABLE chain_of_custody DISABLE TRIGGER USER"))
    db_session.execute(
        text("UPDATE chain_of_custody SET details = '{\"x\": 1}'::jsonb WHERE investigation_id = :i AND seq = 2"),
        {"i": inv},
    )
    db_session.expire_all()
    bad = a.post(f"{base}/custody/verify").json()
    assert bad["valid"] is False and bad["first_invalid_seq"] == 2 and "changed" in bad["reason"]


def test_custody_is_immutable_in_database(new_user, db_session):
    a = new_user("immut@example.com")
    inv = make_case(a)
    upload_one(a, inv)
    for stmt in ("UPDATE chain_of_custody SET action = 'X'", "DELETE FROM chain_of_custody", "TRUNCATE chain_of_custody"):
        with pytest.raises(DBAPIError):
            with db_session.begin_nested():
                db_session.execute(text(stmt))


def test_list_filters_and_pagination(new_user):
    a = new_user("list@example.com")
    inv = make_case(a)
    upload(a, inv, ("report.pdf", PDF, "application/pdf"), ("photo.png", PNG, "image/png"),
           data={"tags": "alpha"})
    upload(a, inv, ("events.csv", b"ts,user\n1,a\n", "text/csv"), ("notes.txt", TXT, "text/plain"))
    url = f"{API}/investigations/{inv}/evidence"

    def total(**params):
        r = a.get(url, params=params)
        assert r.status_code == 200, r.text
        return r.json()["total"]

    assert total() == 4
    assert total(type="pdf") == 1 and total(type="png") == 1
    assert total(category="image") == 1 and total(tag="alpha") == 2
    assert total(status="queued") == 4 and total(integrity="unverified") == 4
    assert total(uploaded_by=a.id) == 4
    assert total(q="report") == 1 and total(q="zzz-nothing") == 0
    assert total(q="EV-2") == 1 and total(q="ev3") == 1
    assert total(q=sha(PDF)[:10]) == 1
    page = a.get(url, params={"page_size": 3, "page": 2}).json()
    assert page["total"] == 4 and len(page["items"]) == 1
    assert [i["evidence_no"] for i in a.get(url).json()["items"]] == [1, 2, 3, 4]


def test_patch_evidence_metadata_only(new_user):
    a = new_user("patch@example.com")
    inv = make_case(a)
    ev = upload_one(a, inv)
    base = f"{API}/investigations/{inv}"
    r = a.patch(f"{base}/evidence/{ev['id']}",
                json={"description": "Updated", "tags": ["Phone", "phone"], "category": "log"})
    assert r.status_code == 200
    assert r.json()["tags"] == ["phone"] and r.json()["category"] == "log"
    assert r.json()["sha256"] == ev["sha256"]
    assert a.patch(f"{base}/evidence/{ev['id']}", json={"category": "bogus"}).status_code == 422
    assert a.patch(f"{base}/evidence/{ev['id']}", json={"sha256": "0" * 64}).status_code == 422
    assert a.post(f"{base}/evidence/{ev['id']}/verify").json()["result"] == "verified"
    actions = [i["action"] for i in a.get(f"{base}/history").json()["items"]]
    assert "EVIDENCE_UPDATED" in actions and "EVIDENCE_UPLOADED" in actions


def test_archived_investigation_rejects_uploads(new_user):
    a = new_user("arch@example.com")
    inv = make_case(a)
    assert a.post(f"{API}/investigations/{inv}/archive").status_code == 200
    r = upload(a, inv, ("a.txt", TXT, "text/plain"))
    assert r.status_code == 409


def test_audit_chain_still_valid_after_evidence_activity(new_user):
    a = new_user("auditok@example.com")
    inv = make_case(a)
    ev = upload_one(a, inv)
    a.post(f"{API}/investigations/{inv}/evidence/{ev['id']}/verify")
    r = a.post(f"{API}/investigations/{inv}/audit/verify").json()
    assert r["valid"] is True and r["entries_checked"] >= 3


def test_integrity_summary(new_user):
    a = new_user("integ@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    first = upload_one(a, inv, "a.txt", b"one\n")
    upload_one(a, inv, "b.txt", b"two\n")
    s = a.get(f"{base}/integrity").json()
    assert s == {"total": 2, "verified": 0, "unverified": 2, "mismatch": 0, "missing": 0,
                 "last_verified_at": None}
    a.post(f"{base}/evidence/{first['id']}/verify")
    s = a.get(f"{base}/integrity").json()
    assert s["verified"] == 1 and s["unverified"] == 1 and s["last_verified_at"] is not None