import io

import pytest
from sqlalchemy import text

from app.services.processing_service import claim_next_job, process_next_job, recover_stale_jobs
from tests.evidence_helpers import (
    API, blob_path, make_case, process_all, remove, sha, tamper, upload, upload_one,
)

LOG = (
    "\n".join(f"2026-01-02T03:04:{i:02d}Z event {i} " + ("needle" if i == 42 else "filler") for i in range(60))
    + "\n"
).encode()
CSV = b"ts,user,when,note\n2026-01-02T03:04:05Z,alice,1767323045,login ok\n2026-01-02T03:05:05Z,bob,1767323105,logout\n"


def jpeg_bytes() -> bytes:
    from PIL import Image

    exif = Image.Exif()
    exif[0x010F] = "TestMake"
    exif[0x0110] = "TestModel"
    buf = io.BytesIO()
    Image.new("RGB", (1200, 800), (10, 120, 200)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_text_evidence_is_processed_and_searchable(new_user, db_session):
    a = new_user("proc@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = upload_one(a, inv, "events.txt", LOG)
    assert ev["status"] == "queued"
    assert process_all(db_session) == 1

    detail = a.get(f"{base}/evidence/{ev['id']}").json()
    assert detail["status"] == "processed" and detail["integrity_status"] == "verified"

    jobs = a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"]
    assert len(jobs) == 1 and jobs[0]["status"] == "succeeded" and jobs[0]["kind"] == "analyze"
    assert jobs[0]["processor_name"] == "text" and jobs[0]["processor_version"] == "1"

    meta = a.get(f"{base}/evidence/{ev['id']}/metadata").json()
    assert meta["processor"] == "text@1" and meta["job_id"] == jobs[0]["id"]
    text_items = {i["key"]: i for i in meta["groups"]["text"]}
    assert text_items["line_count"]["value"] == 60
    file_items = {i["key"]: i for i in meta["groups"]["file"]}
    assert file_items["sha256"]["value"] == ev["sha256"]
    assert file_items["original_modified_time"]["presence"] == "absent"
    assert file_items["original_modified_time"]["value"]["reason"]

    content = a.get(f"{base}/evidence/{ev['id']}/content").json()
    assert content["total"] >= 1 and content["items"][0]["locator"]["lines"][0] == 1
    hits = a.get(f"{base}/evidence/{ev['id']}/content", params={"q": "needle"}).json()
    assert hits["total"] == 1 and "needle" in hits["items"][0]["content"]

    actions = [e["action"] for e in a.get(f"{base}/custody").json()["items"]]
    assert actions == ["UPLOADED", "PROCESSED", "ACCESSED"]


def test_csv_columns_and_mapping_validation(new_user, db_session):
    a = new_user("map@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = upload_one(a, inv, "log.csv", CSV, "text/csv")
    cols_url, map_url = f"{base}/evidence/{ev['id']}/columns", f"{base}/evidence/{ev['id']}/mapping"
    good = {"timestamp_field": "ts", "timezone": "Asia/Kolkata", "title_field": "user", "description_fields": ["note"]}

    before = a.get(cols_url).json()
    assert before["analysed"] is False and before["columns"] == []
    assert a.put(map_url, json=good).status_code == 409  # columns are unknown until analysed

    process_all(db_session)
    cols = a.get(cols_url).json()
    assert cols["analysed"] and cols["mapping_supported"] and cols["columns"] == ["ts", "user", "when", "note"]
    assert {c["column"] for c in cols["timestamp_candidates"]} == {"ts", "when"}

    ok = a.put(map_url, json=good)
    assert ok.status_code == 200 and ok.json()["mapping"]["timezone"] == "Asia/Kolkata"
    assert a.get(cols_url).json()["current_mapping"]["timestamp_field"] == "ts"

    bad_field = a.put(map_url, json={**good, "timestamp_field": "nope"})
    assert bad_field.status_code == 422 and "nope" in bad_field.text
    assert a.put(map_url, json={**good, "title_field": "ghost"}).status_code == 422
    bad_tz = a.put(map_url, json={**good, "timezone": "Mars/Olympus"})
    assert bad_tz.status_code == 422 and "time zone" in bad_tz.text
    assert a.put(map_url, json={**good, "unexpected": 1}).status_code == 422
    assert a.put(map_url, json={**good, "record_path": "/events"}).status_code == 422  # JSON only

    actions = [i["action"] for i in a.get(f"{base}/history").json()["items"]]
    assert "EVIDENCE_MAPPING_UPDATED" in actions


def test_ambiguous_dates_require_an_explicit_date_order(new_user, db_session):
    a = new_user("amb@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = upload_one(a, inv, "d.csv", b"d,x\n03/04/2026,a\n05/06/2026,b\n", "text/csv")
    process_all(db_session)
    cand = a.get(f"{base}/evidence/{ev['id']}/columns").json()["timestamp_candidates"][0]
    assert cand["ambiguous"] is True

    map_url = f"{base}/evidence/{ev['id']}/mapping"
    refused = a.put(map_url, json={"timestamp_field": "d"})
    assert refused.status_code == 422 and "date_order" in refused.text
    ok = a.put(map_url, json={"timestamp_field": "d", "date_order": "dmy"})
    assert ok.status_code == 200
    assert any("time zone" in n for n in ok.json()["notes"])  # naive timestamps: UTC assumption is disclosed


def test_json_record_path_mapping_and_txt_mapping_needs_a_detected_pattern(new_user, db_session):
    a = new_user("json@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    doc = b'{"version": 1, "events": [{"timestamp": "2026-01-02T03:04:05Z", "user": "alice"}, {"timestamp": "2026-01-02T03:05:05Z", "user": "bob"}]}'
    ev = upload_one(a, inv, "e.json", doc, "application/json")
    txt = upload_one(a, inv, "n.txt", b"plain text\n")
    process_all(db_session)

    cols = a.get(f"{base}/evidence/{ev['id']}/columns").json()
    assert cols["record_path_candidates"] == [{"pointer": "/events", "count": 2}]
    map_url = f"{base}/evidence/{ev['id']}/mapping"
    assert a.put(map_url, json={"timestamp_field": "timestamp", "record_path": "/events", "title_field": "user"}).status_code == 200
    assert a.put(map_url, json={"timestamp_field": "timestamp", "record_path": "/nope"}).status_code == 422

    r = a.put(f"{base}/evidence/{txt['id']}/mapping", json={"timestamp_field": "x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"  # no timestamp pattern was detected in this text


def test_image_metadata_and_safe_preview(new_user, db_session):
    pytest.importorskip("PIL")
    from PIL import Image

    a = new_user("img@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    photo = upload_one(a, inv, "photo.jpg", jpeg_bytes(), "image/jpeg")
    note = upload_one(a, inv, "note.txt", b"just text\n")

    refused = a.get(f"{base}/evidence/{photo['id']}/preview")
    assert refused.status_code == 404 and refused.json()["error"]["code"] == "NO_PREVIEW"  # not analysed yet

    assert process_all(db_session) == 2
    exif = {i["key"]: i for i in a.get(f"{base}/evidence/{photo['id']}/metadata").json()["groups"]["exif"]}
    assert exif["Make"]["value"] == "TestMake" and exif["Model"]["presence"] == "present"
    assert exif["DateTimeOriginal"]["presence"] == "absent" and exif["GPS"]["presence"] == "absent"

    r = a.get(f"{base}/evidence/{photo['id']}/preview")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.content[:3] == b"\xff\xd8\xff" and r.headers["x-content-type-options"] == "nosniff"
    with Image.open(io.BytesIO(r.content)) as thumb:
        assert max(thumb.size) <= 640 and len(thumb.getexif()) == 0
    assert a.get(f"{base}/evidence/{note['id']}/preview").json()["error"]["code"] == "NO_PREVIEW"


def test_corrupt_image_fails_cleanly_and_can_be_retried(new_user, db_session):
    pytest.importorskip("PIL")
    from PIL import Image

    a = new_user("bad@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    buf = io.BytesIO()
    Image.new("RGB", (200, 200)).save(buf, "PNG")
    data = buf.getvalue()
    ev = upload_one(a, inv, "broken.png", data[: len(data) // 2], "image/png")  # signature is intact
    assert process_all(db_session) == 1

    assert a.get(f"{base}/evidence/{ev['id']}").json()["status"] == "failed"
    job = a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"][0]
    assert job["status"] == "failed" and job["error_code"] == "CORRUPT_FILE" and job["error_message"]
    meta = a.get(f"{base}/evidence/{ev['id']}/metadata").json()
    assert meta["job_id"] is None and meta["groups"] == {}
    assert "PROCESSING_FAILED" in [e["action"] for e in a.get(f"{base}/custody").json()["items"]]

    retry = a.post(f"{base}/evidence/{ev['id']}/analyze")
    assert retry.status_code == 202 and retry.json()["job"]["kind"] == "analyze"


def test_tampered_or_missing_original_is_never_processed(new_user, db_session):
    a = new_user("tamper@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    e1 = upload_one(a, inv, "t.txt", b"original content\n")
    e2 = upload_one(a, inv, "m.txt", b"other content\n")
    tamper(blob_path(inv, e1["sha256"]), b"changed\n")
    remove(blob_path(inv, e2["sha256"]))
    assert process_all(db_session) == 2

    d1, d2 = (a.get(f"{base}/evidence/{e['id']}").json() for e in (e1, e2))
    assert d1["status"] == "failed" and d1["integrity_status"] == "mismatch"
    assert d2["status"] == "failed" and d2["integrity_status"] == "missing"
    j1 = a.get(f"{base}/evidence/{e1['id']}/jobs").json()["items"][0]
    j2 = a.get(f"{base}/evidence/{e2['id']}/jobs").json()["items"][0]
    assert j1["error_code"] == "INTEGRITY_MISMATCH" and "not processed" in j1["error_message"]
    assert j2["error_code"] == "FILE_MISSING"
    for e in (e1, e2):
        meta = a.get(f"{base}/evidence/{e['id']}/metadata").json()
        assert meta["job_id"] is None and meta["groups"] == {}  # nothing was extracted from altered bytes

    failed = a.get(f"{base}/custody", params={"action": "PROCESSING_FAILED"}).json()["items"]
    assert len(failed) == 2
    details = next(x for x in failed if x["evidence_id"] == e1["id"])["details"]
    assert details["expected_sha256"] == e1["sha256"] and details["actual_sha256"] != e1["sha256"]


def test_reprocessing_is_reproducible(new_user, db_session):
    a = new_user("repro@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = upload_one(a, inv, "log.csv", CSV, "text/csv")
    process_all(db_session)
    r = a.post(f"{base}/evidence/{ev['id']}/analyze")
    assert r.status_code == 202 and r.json()["job"]["kind"] == "reprocess"
    process_all(db_session)

    jobs = a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"]  # newest first
    assert [j["kind"] for j in jobs] == ["reprocess", "analyze"] and all(j["status"] == "succeeded" for j in jobs)
    assert a.get(f"{base}/evidence/{ev['id']}/metadata").json()["job_id"] == jobs[0]["id"]  # latest job is served

    meta_by_job: dict[str, set] = {}
    for job_id, ns, key, presence, value in db_session.execute(
        text("SELECT job_id::text, namespace, key, presence::text, value::text FROM evidence_metadata")
    ):
        meta_by_job.setdefault(job_id, set()).add((ns, key, presence, value))
    chunks_by_job: dict[str, set] = {}
    for job_id, idx, content, locator in db_session.execute(
        text("SELECT job_id::text, chunk_index, content, locator::text FROM evidence_chunks")
    ):
        chunks_by_job.setdefault(job_id, set()).add((idx, content, locator))
    assert len(meta_by_job) == 2 and len(chunks_by_job) == 2
    first, second = meta_by_job.values()
    assert first == second  # identical input + processor + config => identical metadata
    c1, c2 = chunks_by_job.values()
    assert c1 == c2

    rows = db_session.execute(
        text("SELECT DISTINCT config_hash, input_sha256, processor_name, processor_version FROM evidence_processing_jobs")
    ).all()
    assert len(rows) == 1 and rows[0][1] == ev["sha256"] and rows[0][2:] == ("csv", "1")


def test_analyze_conflicts_and_archived_investigations(new_user, db_session):
    a = new_user("conf@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = upload_one(a, inv, "a.txt", b"some text\n")
    url = f"{base}/evidence/{ev['id']}/analyze"
    assert a.post(url).status_code == 409  # the upload already queued a job
    process_all(db_session)
    assert a.post(url).status_code == 202
    assert a.post(url).status_code == 409  # one pending analysis at a time
    process_all(db_session)
    assert a.post(f"{base}/archive").status_code == 200
    assert a.post(url).status_code == 409


def test_verify_all_is_lead_only_and_detects_tampering(new_user, db_session):
    lead, member = new_user("vl@example.com"), new_user("vm@example.com")
    inv = make_case(lead)
    base = f"{API}/investigations/{inv}"
    assert lead.post(f"{base}/members", json={"user_id": member.id}).status_code == 201
    upload_one(lead, inv, "a.txt", b"alpha\n")
    e2 = upload_one(member, inv, "b.txt", b"bravo\n")
    assert process_all(db_session) == 2

    assert member.post(f"{base}/evidence/verify-all").status_code == 403
    tamper(blob_path(inv, e2["sha256"]), b"bravo tampered\n")
    r = lead.post(f"{base}/evidence/verify-all")
    assert r.status_code == 200 and r.json() == {"queued": 2}
    assert lead.post(f"{base}/evidence/verify-all").json() == {"queued": 0}  # already pending
    assert process_all(db_session) == 2

    summary = lead.get(f"{base}/integrity").json()
    assert summary["verified"] == 1 and summary["mismatch"] == 1
    entries = lead.get(f"{base}/custody", params={"action": "HASH_VERIFIED"}).json()["items"]
    assert len(entries) == 2 and all(e["details"]["via"] == "verify-all" for e in entries)
    assert {e["details"]["result"] for e in entries} == {"verified", "mismatch"}


def test_non_member_gets_404_on_analysis_routes(new_user):
    owner, other = new_user("ao@example.com"), new_user("ax@example.com")
    inv, other_case = make_case(owner), make_case(owner, "Second case")
    ev = upload_one(owner, inv, "a.txt", b"hello\n")
    base, eid = f"{API}/investigations/{inv}", ev["id"]

    for method, url in [
        ("get", f"{base}/jobs"), ("get", f"{base}/evidence/{eid}/jobs"),
        ("get", f"{base}/evidence/{eid}/metadata"), ("get", f"{base}/evidence/{eid}/content"),
        ("get", f"{base}/evidence/{eid}/columns"), ("get", f"{base}/evidence/{eid}/preview"),
        ("post", f"{base}/evidence/{eid}/analyze"), ("post", f"{base}/evidence/verify-all"),
    ]:
        assert getattr(other, method)(url).status_code == 404, url
    assert other.put(f"{base}/evidence/{eid}/mapping", json={"timestamp_field": "x"}).status_code == 404

    cross = f"{API}/investigations/{other_case}/evidence/{eid}"
    for tail in ("/jobs", "/metadata", "/content", "/columns", "/preview"):
        assert owner.get(cross + tail).status_code == 404, tail


def test_stale_jobs_are_requeued_or_failed(new_user, db_session):
    a = new_user("stale@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    e1 = upload_one(a, inv, "one.txt", b"first file\n")
    assert claim_next_job(db_session, "dead-worker") is not None
    assert db_session.execute(text("SELECT status::text FROM evidence_processing_jobs")).scalar() == "running"
    assert recover_stale_jobs(db_session) == 0  # claimed just now, not stale

    db_session.execute(text("UPDATE evidence_processing_jobs SET locked_at = now() - interval '2 hours'"))
    db_session.expire_all()
    assert recover_stale_jobs(db_session) == 1
    row = db_session.execute(text("SELECT status::text, attempts FROM evidence_processing_jobs")).one()
    assert tuple(row) == ("queued", 1)
    assert process_all(db_session) == 1
    assert a.get(f"{base}/evidence/{e1['id']}").json()["status"] == "processed"

    e2 = upload_one(a, inv, "two.txt", b"second file\n")
    assert claim_next_job(db_session, "dead-worker-2") is not None
    db_session.execute(text(
        "UPDATE evidence_processing_jobs SET locked_at = now() - interval '2 hours', attempts = 3 WHERE status = 'running'"
    ))
    db_session.expire_all()
    assert recover_stale_jobs(db_session) == 1
    assert a.get(f"{base}/evidence/{e2['id']}").json()["status"] == "failed"
    job = a.get(f"{base}/evidence/{e2['id']}/jobs").json()["items"][0]
    assert job["status"] == "failed" and job["error_code"] == "STALE_JOB"


def test_jobs_overview_filters(new_user, db_session):
    a = new_user("jobs@example.com")
    inv = make_case(a)
    upload_one(a, inv, "a.txt", b"alpha\n")
    upload_one(a, inv, "b.txt", b"bravo\n")
    assert process_next_job(db_session, "w") is True  # only the oldest job

    url = f"{API}/investigations/{inv}/jobs"

    def total(**params):
        r = a.get(url, params=params)
        assert r.status_code == 200, r.text
        return r.json()["total"]

    assert total() == 2 and total(status="queued") == 1 and total(status="succeeded") == 1
    assert total(kind="analyze") == 2 and total(kind="verify_hash") == 0
    assert a.get(url, params={"status": "bogus"}).status_code == 422


def test_hash_chains_stay_valid_after_processing(new_user, db_session):
    a = new_user("chains@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    upload_one(a, inv, "a.txt", b"alpha\n")
    csv_ev = upload_one(a, inv, "b.csv", CSV, "text/csv")
    process_all(db_session)
    a.post(f"{base}/evidence/{csv_ev['id']}/analyze")
    process_all(db_session)

    custody = a.post(f"{base}/custody/verify").json()
    assert custody["valid"] is True and custody["entries_checked"] == 6
    assert a.post(f"{base}/audit/verify").json()["valid"] is True