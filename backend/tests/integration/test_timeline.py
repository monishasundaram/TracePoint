import csv
import io
import json
import uuid

from tests.evidence_helpers import API, blob_path, make_case, process_all, tamper, upload_one

LOG = (
    "ts,user,action\n"
    "2026-01-02 08:30:00,alice,login\n"
    "2026-01-02 08:31:00,bob,upload\n"
    "2026-01-02 08:29:00,carol,view\n"  # earlier than the row before it
    "2026-01-02 08:35:00,dave,download\n"
    "2026-01-02 08:36:00,erin,logout\n"
    "bad time,frank,oops\n"
).encode()
KOLKATA = {"timestamp_field": "ts", "timezone": "Asia/Kolkata", "title_field": "user", "description_fields": ["action"]}


def prepare(actor, inv, db_session, name="log.csv", content=LOG, mapping=KOLKATA, mime="text/csv"):
    """Upload, analyse, and save a timestamp mapping. Returns the evidence record."""
    ev = upload_one(actor, inv, name, content, mime)
    process_all(db_session)
    r = actor.put(f"{API}/investigations/{inv}/evidence/{ev['id']}/mapping", json=mapping)
    assert r.status_code == 200, r.text
    return ev


def extract(actor, inv, ev, expect=200):
    r = actor.post(f"{API}/investigations/{inv}/evidence/{ev['id']}/events/extract")
    assert r.status_code == expect, r.text
    return r.json()


def events(actor, inv, **params):
    r = actor.get(f"{API}/investigations/{inv}/events", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_extract_csv_events_end_to_end(new_user, db_session):
    a = new_user("tl1@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = prepare(a, inv, db_session)
    out = extract(a, inv, ev)
    assert (out["created"], out["updated"], out["removed"]) == (6, 0, 0) and out["truncated"] is False
    assert out["status_counts"] == {"parsed": 5, "missing": 0, "ambiguous": 0, "invalid": 1}
    assert out["job"]["kind"] == "extract_events" and out["job"]["status"] == "succeeded"
    assert any("invalid timestamps" in w for w in out["warnings"])

    page = events(a, inv)
    assert page["total"] == 5 and page["undated_total"] is None
    assert [i["title"] for i in page["items"]] == ["carol", "alice", "bob", "dave", "erin"]  # chronological
    carol, alice = page["items"][0], page["items"][1]
    assert carol["occurred_at_utc"].startswith("2026-01-02T02:59:00")  # 08:29 IST
    assert alice["occurred_at_utc"].startswith("2026-01-02T03:00:00")
    assert alice["original_timestamp_text"] == "2026-01-02 08:30:00" and alice["original_tz"] == "Asia/Kolkata"
    assert alice["tz_basis"] == "configured" and alice["origin"] == "extracted"
    assert alice["evidence_display_id"] == "EV-0001" and alice["display_id"] == "EVT-0001"

    with_undated = events(a, inv, include_undated="true")
    assert with_undated["undated_total"] == 1
    frank = with_undated["undated"][0]
    assert frank["title"] == "frank" and frank["timestamp_status"] == "invalid" and "unrecognised" in frank["timestamp_note"]
    assert frank["occurred_at_utc"] is None

    detail = a.get(f"{base}/events/{alice['id']}").json()
    assert detail["source_locator"] == {"row": 1} and detail["annotations"] == []
    assert detail["raw_record"] == {"ts": "2026-01-02 08:30:00", "user": "alice", "action": "login"}
    assert detail["evidence_filename"] == "log.csv" and detail["description"] == "action: login"

    jobs = a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"]
    assert {j["kind"] for j in jobs} == {"analyze", "extract_events"}
    assert "EVENTS_EXTRACTED" in [e["action"] for e in a.get(f"{base}/custody").json()["items"]]


def test_extract_preconditions(new_user, db_session):
    a = new_user("tl2@example.com")
    inv = make_case(a)
    ev = upload_one(a, inv, "log.csv", LOG, "text/csv")
    url = f"{API}/investigations/{inv}/evidence/{ev['id']}/events/extract"
    assert a.post(url).status_code == 409  # no mapping saved yet
    png = upload_one(a, inv, "pic.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16, "image/png")
    r = a.post(f"{API}/investigations/{inv}/evidence/{png['id']}/events/extract")
    assert r.status_code == 422 and r.json()["error"]["code"] == "EXTRACTION_NOT_SUPPORTED"
    assert a.post(f"{API}/investigations/{inv}/evidence/{uuid.uuid4()}/events/extract").status_code == 404


def test_reextracting_updates_events_in_place(new_user, db_session):
    a = new_user("tl3@example.com")
    inv = make_case(a)
    ev = prepare(a, inv, db_session)
    extract(a, inv, ev)
    before = {i["id"]: i for i in events(a, inv, include_undated="true")["items"]}

    r = a.put(f"{API}/investigations/{inv}/evidence/{ev['id']}/mapping", json={**KOLKATA, "timezone": "UTC"})
    assert r.status_code == 200
    out = extract(a, inv, ev)
    assert (out["created"], out["updated"], out["removed"]) == (0, 6, 0)

    after = {i["id"]: i for i in events(a, inv, include_undated="true")["items"]}
    assert set(after) == set(before)  # same events, same identities
    alice_id = next(i for i, e in before.items() if e["title"] == "alice")
    assert before[alice_id]["occurred_at_utc"].startswith("2026-01-02T03:00:00")
    assert after[alice_id]["occurred_at_utc"].startswith("2026-01-02T08:30:00")  # the instant moved, the event did not
    assert after[alice_id]["event_no"] == before[alice_id]["event_no"]
    assert after[alice_id]["original_tz"] == "UTC"


def test_reextracting_removes_events_that_no_longer_exist(new_user, db_session):
    a = new_user("tl4@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    doc = {
        "events": [{"timestamp": f"2026-01-02T03:0{i}:05Z", "user": u} for i, u in enumerate("abc")],
        "alt": [{"timestamp": "2026-02-01T00:00:00Z", "user": "z"}],
    }
    ev = prepare(a, inv, db_session, "e.json", json.dumps(doc).encode(),
                 {"timestamp_field": "timestamp", "record_path": "/events", "title_field": "user"}, "application/json")
    assert extract(a, inv, ev)["created"] == 3
    first = events(a, inv)["items"][0]
    assert a.post(f"{base}/events/{first['id']}/annotations", json={"body": "note"}).status_code == 201

    r = a.put(f"{base}/evidence/{ev['id']}/mapping",
              json={"timestamp_field": "timestamp", "record_path": "/alt", "title_field": "user"})
    assert r.status_code == 200
    out = extract(a, inv, ev)
    assert (out["created"], out["updated"], out["removed"]) == (1, 0, 3)
    page = events(a, inv)
    assert page["total"] == 1 and page["items"][0]["title"] == "z" and page["items"][0]["display_id"] == "EVT-0004"
    assert a.get(f"{base}/events/{first['id']}").status_code == 404  # removed, annotation went with it


def test_text_mapping_rules(new_user, db_session):
    a = new_user("tl5@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    iso = upload_one(a, inv, "app.txt", b"2026-01-02T03:04:05Z start\n2026-01-02T03:04:06Z stop\n")
    sys_ev = upload_one(a, inv, "sys.txt", b"Jan  5 03:04:05 host a\nJan  5 03:04:06 host b\n")
    process_all(db_session)

    cols = a.get(f"{base}/evidence/{iso['id']}/columns").json()
    assert cols["mapping_supported"] is True and [c["kind"] for c in cols["timestamp_candidates"]] == ["iso8601"]
    url = f"{base}/evidence/{iso['id']}/mapping"
    assert a.put(url, json={"timestamp_field": "iso8601"}).status_code == 200
    assert a.put(url, json={"timestamp_field": "slash_date_time"}).status_code == 422  # not detected in this file
    assert a.put(url, json={"timestamp_field": "iso8601", "title_field": "x"}).status_code == 422  # not for text

    sys_url = f"{base}/evidence/{sys_ev['id']}/mapping"
    missing_year = a.put(sys_url, json={"timestamp_field": "syslog_no_year"})
    assert missing_year.status_code == 422 and "assume_year" in missing_year.text
    ok = a.put(sys_url, json={"timestamp_field": "syslog_no_year", "assume_year": 2026, "timezone": "UTC"})
    assert ok.status_code == 200 and ok.json()["mapping"]["assume_year"] == 2026


def test_text_extraction_with_an_assumed_year(new_user, db_session):
    a = new_user("tl6@example.com")
    inv = make_case(a)
    ev = prepare(a, inv, db_session, "sys.txt", b"Jan  5 03:04:05 host a\nJan  5 03:04:06 host b\n\nno stamp\n",
                 {"timestamp_field": "syslog_no_year", "assume_year": 2026, "timezone": "UTC"}, "text/plain")
    out = extract(a, inv, ev)
    assert out["created"] == 2 and out["status_counts"]["parsed"] == 2
    assert any("non-empty line" in w for w in out["warnings"])  # the unstamped line is reported, not hidden
    items = events(a, inv)["items"]
    assert items[0]["occurred_at_utc"].startswith("2026-01-05T03:04:05") and items[0]["tz_basis"] == "configured"
    assert items[0]["title"].startswith("Jan  5 03:04:05 host a")


def test_ambiguous_dates_are_kept_as_undated_events(new_user, db_session):
    a = new_user("tl7@example.com")
    inv = make_case(a)
    content = ("d,x\n" + "13/04/2026,a\n" * 5 + "03/04/2026,b\n").encode()
    ev = prepare(a, inv, db_session, "d.csv", content, {"timestamp_field": "d"})
    out = extract(a, inv, ev)
    assert out["status_counts"] == {"parsed": 5, "missing": 0, "ambiguous": 1, "invalid": 0}
    assert any("date_order" in w for w in out["warnings"])
    page = events(a, inv, include_undated="true")
    assert page["total"] == 5 and page["undated_total"] == 1
    amb = page["undated"][0]
    assert amb["timestamp_status"] == "ambiguous" and "date_order" in amb["timestamp_note"]
    assert events(a, inv, timestamp_status="ambiguous")["total"] == 1


def test_event_filters_search_and_pagination(new_user, db_session):
    a = new_user("tl8@example.com")
    inv = make_case(a)
    ev = prepare(a, inv, db_session)
    extract(a, inv, ev)
    assert events(a, inv, **{"from": "2026-01-02T03:01:00Z"})["total"] == 3
    assert events(a, inv, to="2026-01-02T03:01:00Z")["total"] == 3
    assert events(a, inv, **{"from": "2026-01-02T03:01:00Z", "to": "2026-01-02T03:01:00Z"})["total"] == 1
    assert events(a, inv, q="bob")["total"] == 1 and events(a, inv, q="upload")["total"] == 1
    assert events(a, inv, q="nobody-here")["total"] == 0
    assert events(a, inv, origin="manual")["total"] == 0 and events(a, inv, origin="extracted")["total"] == 5
    assert events(a, inv, evidence_id=ev["id"])["total"] == 5
    assert events(a, inv, evidence_id=str(uuid.uuid4()))["total"] == 0
    first = events(a, inv)["items"][0]
    assert events(a, inv, group_key=first["group_key"])["total"] == 1
    paged = events(a, inv, page_size=2)
    assert paged["total"] == 5 and len(paged["items"]) == 2
    invalid = events(a, inv, timestamp_status="invalid", include_undated="true")
    assert invalid["total"] == 1 and invalid["undated_total"] is None  # an explicit status filter replaces the split
    assert a.get(f"{API}/investigations/{inv}/events", params={"timestamp_status": "bogus"}).status_code == 422


def test_manual_events_lifecycle_and_permissions(new_user, db_session):
    lead, member, other = new_user("l@example.com"), new_user("m@example.com"), new_user("o@example.com")
    inv = make_case(lead)
    base = f"{API}/investigations/{inv}"
    assert lead.post(f"{base}/members", json={"user_id": member.id}).status_code == 201
    assert lead.post(f"{base}/members", json={"user_id": other.id}).status_code == 201
    ev = prepare(lead, inv, db_session)
    extract(lead, inv, ev)

    r = member.post(f"{base}/events", json={"title": "Phone seized", "occurred_at": "2026-01-02T08:00:00+05:30",
                                            "description": "Bagged and tagged"})
    assert r.status_code == 201, r.text
    manual = r.json()
    assert manual["origin"] == "manual" and manual["occurred_at_utc"].startswith("2026-01-02T02:30:00")
    assert manual["original_tz"] == "+05:30" and manual["tz_basis"] == "explicit_offset"
    assert manual["created_by"] == member.id and manual["evidence_display_id"] is None

    naive = member.post(f"{base}/events", json={"title": "No zone given", "occurred_at": "2026-01-02 08:00:00"})
    assert naive.status_code == 422 and "time zone" in naive.text
    zoned = member.post(f"{base}/events", json={"title": "Zone given", "occurred_at": "2026-01-02 08:00:00",
                                                "timezone": "Asia/Kolkata", "evidence_id": ev["id"]})
    assert zoned.status_code == 201 and zoned.json()["tz_basis"] == "configured"
    assert zoned.json()["evidence_display_id"] == "EV-0001"
    amb = member.post(f"{base}/events", json={"title": "Ambiguous date", "occurred_at": "03/04/2026", "timezone": "UTC"})
    assert amb.status_code == 422 and "date_order" in amb.text
    assert member.post(f"{base}/events", json={"title": "Garbage", "occurred_at": "soon", "timezone": "UTC"}).status_code == 422
    assert member.post(f"{base}/events", json={"title": "Bad ref", "occurred_at": "2026-01-02T00:00:00Z",
                                               "evidence_id": str(uuid.uuid4())}).status_code == 422
    assert member.post(f"{base}/events", json={"title": "Extra", "occurred_at": "2026-01-02T00:00:00Z",
                                               "origin": "extracted"}).status_code == 422

    url = f"{base}/events/{manual['id']}"
    assert member.patch(url, json={"title": "Phone seized (iPhone)"}).json()["title"] == "Phone seized (iPhone)"
    assert other.patch(url, json={"title": "hijack"}).status_code == 403  # neither author nor lead
    assert lead.patch(url, json={"description": "Updated by the lead"}).status_code == 200
    assert member.patch(url, json={"timezone": "UTC"}).status_code == 422  # time fields travel together
    moved = member.patch(url, json={"occurred_at": "2026-01-03T00:00:00Z"})
    assert moved.status_code == 200 and moved.json()["occurred_at_utc"].startswith("2026-01-03T00:00:00")

    extracted = events(lead, inv, origin="extracted")["items"][0]
    for call in (lambda: lead.patch(f"{base}/events/{extracted['id']}", json={"title": "edited"}),
                 lambda: lead.delete(f"{base}/events/{extracted['id']}")):
        r = call()
        assert r.status_code == 409 and r.json()["error"]["code"] == "EVENT_READ_ONLY"

    assert other.delete(url).status_code == 403
    assert member.delete(url).status_code == 204
    assert member.delete(url).status_code == 404
    assert lead.delete(f"{base}/events/{zoned.json()['id']}").status_code == 204  # a lead may delete anyone's
    actions = [i["action"] for i in lead.get(f"{base}/history").json()["items"]]
    assert {"EVENT_CREATED", "EVENT_UPDATED", "EVENT_DELETED"} <= set(actions)


def test_annotations(new_user, db_session):
    a = new_user("tl10@example.com", "Ann Notator")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = prepare(a, inv, db_session)
    extract(a, inv, ev)
    eid = events(a, inv)["items"][0]["id"]
    r = a.post(f"{base}/events/{eid}/annotations", json={"body": "Checked against the door log"})
    assert r.status_code == 201 and r.json()["author_name"] == "Ann Notator"
    detail = a.get(f"{base}/events/{eid}").json()
    assert [n["body"] for n in detail["annotations"]] == ["Checked against the door log"]
    assert a.post(f"{base}/events/{eid}/annotations", json={"body": ""}).status_code == 422
    assert a.post(f"{base}/events/{uuid.uuid4()}/annotations", json={"body": "x"}).status_code == 404
    assert a.post(f"{base}/archive").status_code == 200
    assert a.post(f"{base}/events/{eid}/annotations", json={"body": "late"}).status_code == 409


def test_compare_sources(new_user, db_session):
    a = new_user("tl11@example.com")
    inv = make_case(a)
    other_case = make_case(a, "Another case")
    utc_map = {"timestamp_field": "ts", "timezone": "UTC", "title_field": "u"}
    first = prepare(a, inv, db_session, "a.csv", ("ts,u\n" + "".join(f"2026-01-02 03:0{i}:00,a{i}\n" for i in range(5))).encode(), utc_map)
    second = prepare(a, inv, db_session, "b.csv", ("ts,u\n" + "".join(f"2026-01-02 03:0{i}:00,b{i}\n" for i in range(2, 7))).encode(), utc_map)
    foreign = upload_one(a, other_case, "c.csv", b"ts\n2026-01-02 03:00:00\n", "text/csv")
    extract(a, inv, first)
    extract(a, inv, second)
    url = f"{API}/investigations/{inv}/timeline/compare"

    r = a.get(url, params=[("evidence_id", first["id"]), ("evidence_id", second["id"])])
    assert r.status_code == 200, r.text
    body = r.json()
    assert [s["evidence_display_id"] for s in body["sources"]] == ["EV-0001", "EV-0002"]
    assert body["overlap_start"].startswith("2026-01-02T03:02:00") and body["overlap_end"].startswith("2026-01-02T03:04:00")
    assert body["events_in_overlap"] == {first["id"]: 3, second["id"]: 3} and len(body["merged"]) == 6
    times = [e["occurred_at_utc"] for e in body["merged"]]
    assert times == sorted(times) and body["merged_truncated"] is False
    assert any("assumed" in n for n in body["notes"]) is False  # the zone was configured, not assumed

    assert a.get(url, params=[("evidence_id", first["id"])]).status_code == 422
    assert a.get(url, params=[("evidence_id", first["id"]), ("evidence_id", first["id"])]).status_code == 422
    assert a.get(url, params=[("evidence_id", first["id"]), ("evidence_id", foreign["id"])]).status_code == 404


def test_anomalies_endpoint(new_user, db_session):
    a = new_user("tl12@example.com")
    inv = make_case(a)
    ev = prepare(a, inv, db_session, mapping={"timestamp_field": "ts", "title_field": "user"})  # no time zone
    extract(a, inv, ev)
    r = a.get(f"{API}/investigations/{inv}/timeline/anomalies")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["events_examined"] == 6 and "not a validated" in body["notice"] and body["parameters"]["gap_factor"] == 10.0
    by_rule = {x["rule_id"]: x for x in body["anomalies"]}
    assert set(by_rule) == {"R-ORDER-001", "R-TS-001", "R-TZ-001"}
    order = by_rule["R-ORDER-001"]
    assert order["event_display_ids"] == ["EVT-0002", "EVT-0003"] and order["details"]["backwards_seconds"] == 120
    assert order["evidence_display_id"] == "EV-0001" and "not a validated" in order["notice"]
    assert by_rule["R-TS-001"]["details"] == {"status": "invalid", "count": 1}
    assert by_rule["R-TZ-001"]["details"]["count"] == 5
    assert a.get(f"{API}/investigations/{inv}/timeline/anomalies", params={"evidence_id": ev["id"]}).status_code == 200
    assert a.get(f"{API}/investigations/{inv}/timeline/anomalies", params={"evidence_id": str(uuid.uuid4())}).status_code == 404


def test_export_csv_json_custody_and_formula_guard(new_user, db_session):
    a = new_user("tl13@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    content = 'ts,user\n2026-01-02 03:00:00,"=HYPERLINK(""http://evil"")"\n2026-01-02 03:01:00,plain\n'.encode()
    ev = prepare(a, inv, db_session, "x.csv", content, {"timestamp_field": "ts", "timezone": "UTC", "title_field": "user"})
    extract(a, inv, ev)

    r = a.get(f"{base}/timeline/export", params={"format": "csv"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="timeline-INV-' in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[0]["event_id"] == "EVT-0001" and rows[0]["evidence_id"] == "EV-0001"
    assert rows[0]["title"] == "'=HYPERLINK(\"http://evil\")"  # a spreadsheet would otherwise run this as a formula
    assert rows[0]["occurred_at_utc"].startswith("2026-01-02T03:00:00") and rows[0]["source_locator"] == '{"row":1}'
    assert rows[1]["title"] == "plain"

    def exported():
        return a.get(f"{base}/custody", params={"action": "EXPORTED"}).json()["items"]

    assert len(exported()) == 1 and exported()[0]["details"] == {"what": "timeline events", "format": "csv", "events": 2}
    j = a.get(f"{base}/timeline/export", params={"format": "json"})
    payload = j.json()
    assert payload["count"] == 2 and payload["investigation"].startswith("INV-") and payload["events"][0]["evidence_id"] == "EV-0001"
    assert len(exported()) == 2
    none = a.get(f"{base}/timeline/export", params={"format": "json", "origin": "manual"}).json()
    assert none["count"] == 0 and none["events"] == [] and len(exported()) == 2  # nothing exported, nothing logged per item
    assert a.get(f"{base}/timeline/export", params={"format": "xml"}).status_code == 422
    assert "EVENTS_EXPORTED" in [i["action"] for i in a.get(f"{base}/history").json()["items"]]


def test_non_member_gets_404_on_every_timeline_route(new_user, db_session):
    owner, other = new_user("own@example.com"), new_user("out@example.com")
    inv, second_case = make_case(owner), make_case(owner, "Second case")
    ev = prepare(owner, inv, db_session)
    extract(owner, inv, ev)
    eid = events(owner, inv)["items"][0]["id"]
    base = f"{API}/investigations/{inv}"

    for method, url in [
        ("get", f"{base}/events"), ("get", f"{base}/events/{eid}"), ("post", f"{base}/events/{eid}/annotations"),
        ("post", f"{base}/evidence/{ev['id']}/events/extract"), ("get", f"{base}/timeline/anomalies"),
        ("get", f"{base}/timeline/export"), ("get", f"{base}/timeline/compare"),
    ]:
        kwargs = {"json": {"body": "x"}} if url.endswith("/annotations") else {}
        assert getattr(other, method)(url, **kwargs).status_code == 404, url
    assert other.post(f"{base}/events", json={"title": "x y z", "occurred_at": "2026-01-01T00:00:00Z"}).status_code == 404
    assert other.patch(f"{base}/events/{eid}", json={"title": "xyz"}).status_code == 404
    assert other.delete(f"{base}/events/{eid}").status_code == 404
    assert owner.get(f"{API}/investigations/{second_case}/events/{eid}").status_code == 404  # no cross-case access


def test_extraction_refuses_a_modified_original(new_user, db_session):
    a = new_user("tl15@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = prepare(a, inv, db_session)
    tamper(blob_path(inv, ev["sha256"]), b"ts,user\n2026-01-02 03:00:00,changed\n")
    r = a.post(f"{base}/evidence/{ev['id']}/events/extract")
    assert r.status_code == 409 and r.json()["error"]["code"] == "INTEGRITY_MISMATCH"
    assert "does not establish" in r.json()["error"]["message"]
    assert events(a, inv, include_undated="true")["total"] == 0
    failed = [j for j in a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"] if j["kind"] == "extract_events"]
    assert len(failed) == 1 and failed[0]["status"] == "failed" and failed[0]["error_code"] == "INTEGRITY_MISMATCH"
    assert a.get(f"{base}/evidence/{ev['id']}").json()["integrity_status"] == "mismatch"
    assert "EVENT_EXTRACTION_FAILED" in [e["action"] for e in a.get(f"{base}/custody").json()["items"]]


def test_hash_chains_stay_valid_through_the_timeline_workflow(new_user, db_session):
    a = new_user("tl16@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = prepare(a, inv, db_session)
    extract(a, inv, ev)
    extract(a, inv, ev)  # re-extraction is also recorded
    a.post(f"{base}/events", json={"title": "Manual note", "occurred_at": "2026-01-02T00:00:00Z"})
    a.get(f"{base}/timeline/export", params={"format": "csv"})
    custody = a.post(f"{base}/custody/verify").json()
    assert custody["valid"] is True and custody["entries_checked"] >= 5
    assert a.post(f"{base}/audit/verify").json()["valid"] is True
