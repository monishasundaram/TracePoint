from tests.helpers import API
from tests.evidence_helpers import upload_one


def _create(actor, title):
    response = actor.post(f"{API}/investigations", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


def test_dashboard_summary_and_activity_are_membership_scoped(new_user):
    lead = new_user("dashboard-lead@example.com")
    member = new_user("dashboard-member@example.com")
    outsider = new_user("dashboard-outsider@example.com")
    lead_case = _create(lead, "Visible dashboard case")
    outsider_case = _create(outsider, "Private dashboard case")

    summary = lead.get(f"{API}/dashboard/summary")
    assert summary.status_code == 200, summary.text
    assert summary.json() == {
        "investigations_total": 1,
        "investigations_open": 1,
        "investigations_active": 0,
        "evidence_total": 0,
        "events_total": 0,
        "findings_total": 0,
    }

    activity = lead.get(f"{API}/dashboard/activity")
    assert activity.status_code == 200, activity.text
    activity_body = activity.json()
    assert len(activity_body["activity_by_day"]) == 14
    assert sum(item["count"] for item in activity_body["activity_by_day"]) == 1
    assert len(activity_body["recent_activity"]) == 1
    recent = activity_body["recent_activity"][0]
    assert recent["action"] == "INVESTIGATION_CREATED"
    assert recent["investigation_id"] == lead_case["id"]
    assert recent["case_number"] == lead_case["case_number"]
    assert recent["investigation_title"] == lead_case["title"]
    assert outsider_case["id"] not in str(activity_body)

    upload_one(lead, lead_case["id"], "dashboard-note.txt", b"Synthetic dashboard evidence")
    assert lead.get(f"{API}/dashboard/summary").json()["evidence_total"] == 1

    added = lead.post(
        f"{API}/investigations/{lead_case['id']}/members",
        json={"user_id": member.id},
    )
    assert added.status_code == 201, added.text
    member_summary = member.get(f"{API}/dashboard/summary").json()
    assert member_summary["investigations_total"] == 1
    assert member_summary["evidence_total"] == 1


def test_dashboard_requires_authentication(make_client):
    client = make_client()
    assert client.get(f"{API}/dashboard/summary").status_code == 401
    assert client.get(f"{API}/dashboard/activity").status_code == 401
