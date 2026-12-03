from datetime import datetime, timedelta, timezone

from app.timeline_engine.anomalies import (
    AnomalyParams, EventPoint, check_metadata_dates, detect_anomalies, parse_exif_datetime,
)
from app.timeline_engine.compare import compare_sources
from app.timeline_engine.grouping import minute_group_key

UTC = timezone.utc
T0 = datetime(2026, 1, 2, 3, 0, 0, tzinfo=UTC)
NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)


def pt(i, offset=None, evidence="E1", seq=None, status="parsed", tz="configured", origin="extracted"):
    when = T0 + timedelta(seconds=offset) if offset is not None and status == "parsed" else None
    return EventPoint(f"ev{i}", evidence, when, status, tz if when else "none", origin, seq)


def rules(anomalies, rule_id):
    return [a for a in anomalies if a.rule_id == rule_id]


def test_order_rule_flags_backwards_jumps_beyond_tolerance_only():
    pts = [pt(1, 0, seq=1), pt(2, 60, seq=2), pt(3, 30, seq=3), pt(4, 90, seq=4), pt(5, 89, seq=5), pt(6, 87, seq=6)]
    found = rules(detect_anomalies(pts, now=NOW), "R-ORDER-001")
    assert [a.event_ids for a in found] == [["ev2", "ev3"], ["ev5", "ev6"]]  # 1s back is within tolerance
    assert found[0].details["backwards_seconds"] == 30 and found[0].details["records"] == [2, 3]
    assert "not a validated detector" in found[0].notice


def test_order_is_judged_per_source_and_ignores_manual_events():
    pts = [pt(1, 0, "A", seq=1), pt(2, 100, "B", seq=1), pt(3, 50, "A", seq=2), pt(4, 10, None, seq=3, origin="manual")]
    assert rules(detect_anomalies(pts, now=NOW), "R-ORDER-001") == []  # A and B are each in order


def test_gap_rule_needs_enough_events_and_uses_the_larger_threshold():
    steady = [pt(i, i * 60) for i in range(30)]
    after = [pt(100 + i, 30 * 60 + 5 * 3600 + i * 60) for i in range(5)]
    found = rules(detect_anomalies(steady + after, now=NOW), "R-GAP-001")
    assert len(found) == 1 and found[0].details["duration_seconds"] == 5 * 3600 + 60
    assert found[0].event_ids == ["ev29", "ev100"] and found[0].details["median_interval_seconds"] == 60
    assert rules(detect_anomalies(steady[:10] + after[:2], now=NOW), "R-GAP-001") == []  # fewer than 20 events
    just_under = steady + [pt(200, 29 * 60 + 3500)]
    assert rules(detect_anomalies(just_under, now=NOW), "R-GAP-001") == []  # below the 1h floor


def test_density_rule_flags_bursts_against_the_sources_own_baseline():
    quiet = [pt(f"q{m}{k}", m * 60 + k) for m in range(60) for k in range(2)]
    burst = [pt(f"b{k}", 61 * 60 + k) for k in range(40)]
    found = rules(detect_anomalies(quiet + burst, now=NOW), "R-DENSITY-001")
    assert len(found) == 1 and found[0].details["count"] == 40 and found[0].details["median_count"] == 2
    assert len(found[0].event_ids) == 20  # capped list of examples
    assert rules(detect_anomalies(quiet[:8] + burst, now=NOW), "R-DENSITY-001") == []  # fewer than 10 active minutes


def test_undated_events_are_reported_by_status():
    pts = [pt(1, 0), pt(2, status="ambiguous"), pt(3, status="invalid"), pt(4, status="invalid"), pt(5, status="missing")]
    found = {a.details["status"]: a for a in rules(detect_anomalies(pts, now=NOW), "R-TS-001")}
    assert set(found) == {"ambiguous", "invalid", "missing"}
    assert found["invalid"].details["count"] == 2 and found["invalid"].severity == "warning"
    assert found["missing"].severity == "info"


def test_assumed_time_zone_is_called_out():
    pts = [pt(1, 0, tz="assumed_utc"), pt(2, 10, tz="assumed_utc"), pt(3, 20, tz="configured")]
    found = rules(detect_anomalies(pts, now=NOW), "R-TZ-001")
    assert len(found) == 1 and found[0].details["count"] == 2


def test_future_rule_uses_the_injected_clock_and_includes_manual_events():
    day = 86400
    future_offset = (NOW - T0).total_seconds()
    pts = [pt(1, future_offset + 2 * day), pt(2, future_offset + 3600), pt(3, future_offset + 5 * day, None, origin="manual")]
    found = rules(detect_anomalies(pts, now=NOW), "R-FUTURE-001")
    assert {a.evidence_id for a in found} == {"E1", None}
    e1 = next(a for a in found if a.evidence_id == "E1")
    assert e1.event_ids == ["ev1"] and e1.details["count"] == 1  # +1h is inside the 24h margin


def test_rule_output_is_capped_with_a_visible_remainder():
    pts = []
    for i in range(1, 12):
        pts += [pt(f"a{i}", 1000 - i * 10, seq=2 * i), pt(f"b{i}", 1000 - i * 10 - 5, seq=2 * i + 1)]
    pts.sort(key=lambda p: p.seq)
    found = rules(detect_anomalies(pts, now=NOW, params=AnomalyParams(max_items_per_rule=3)), "R-ORDER-001")
    assert len(found) == 4 and found[-1].title == "More results not listed" and found[-1].details["omitted"] > 0


def test_pdf_date_inconsistency_rule():
    upload = datetime(2026, 1, 2, 12, tzinfo=UTC)
    bad = check_metadata_dates(evidence_id="E1", label="EV-0001", uploaded_at=upload,
                               pdf_creation_iso="2026-01-02T10:00:00+00:00", pdf_modification_iso="2026-01-01T10:00:00+00:00")
    assert [a.rule_id for a in bad] == ["R-META-001"]
    ok = check_metadata_dates(evidence_id="E1", label="EV-0001", uploaded_at=upload,
                              pdf_creation_iso="2026-01-01T10:00:00+00:00", pdf_modification_iso="2026-01-02T10:00:00+00:00")
    assert ok == []
    mixed = check_metadata_dates(evidence_id="E1", label="EV-0001", uploaded_at=upload,
                                 pdf_creation_iso="2026-01-02T10:00:00", pdf_modification_iso="2026-01-01T10:00:00+00:00")
    assert mixed == []  # naive vs aware cannot be compared


def test_exif_future_rule_allows_for_unknown_time_zones():
    upload = datetime(2026, 1, 2, 12, tzinfo=UTC)

    def run(exif, offset=None):
        return check_metadata_dates(evidence_id="E1", label="EV-0001", uploaded_at=upload,
                                    exif_datetime_original=exif, exif_offset=offset)

    assert [a.rule_id for a in run("2026:01:03 03:00:00")] == ["R-META-002"]  # 15h ahead > any zone shift
    assert run("2026:01:03 01:00:00") == []  # 13h ahead could be a zone difference
    assert [a.rule_id for a in run("2026:01:02 17:40:00", "+05:30")] == ["R-META-002"]  # 10 minutes ahead, zone known
    assert run("2026:01:02 17:33:00", "+05:30") == []  # 3 minutes: within tolerance
    assert run("not a date") == [] and parse_exif_datetime("2026:13:40 00:00:00") is None


def test_compare_overlap_alignment_and_notes():
    a = [pt(f"a{i}", i * 60, "A") for i in range(10)]
    b = [pt(f"b{i}", 300 + i * 60, "B", tz="assumed_utc") for i in range(10)]
    r = compare_sources(a + b + [pt("u", status="missing", evidence="A")], ["A", "B"])
    sa, sb = r.sources
    assert (sa.total, sa.dated, sa.undated) == (11, 10, 1) and sb.assumed_tz == 10
    assert r.overlap_start == T0 + timedelta(seconds=300) and r.overlap_end == T0 + timedelta(seconds=540)
    assert r.events_in_overlap == {"A": 5, "B": 5} and len(r.merged) == 10
    assert [p.occurred_at for p in r.merged] == sorted(p.occurred_at for p in r.merged)
    assert any("assumed UTC" in n for n in r.notes)


def test_compare_disjoint_single_source_and_truncation():
    r = compare_sources([pt(1, 0, "A"), pt(2, 1000, "B")], ["A", "B"])
    assert r.overlap_start is None and any("do not overlap" in n for n in r.notes)
    r = compare_sources([pt(1, 0, "A")], ["A", "B"])
    assert any("no dated events" in n for n in r.notes) and any("At least two" in n for n in r.notes)
    a = [pt(f"a{i}", i, "A") for i in range(30)]
    b = [pt(f"b{i}", i, "B") for i in range(30)]
    r = compare_sources(a + b, ["A", "B"], merged_limit=10)
    assert len(r.merged) == 10 and r.merged_truncated and sum(r.events_in_overlap.values()) == 60


def test_minute_group_key():
    when = datetime(2026, 1, 2, 3, 4, 59, tzinfo=UTC)
    assert minute_group_key("E1", when) == "E1:202601020304"
    assert minute_group_key("E1", when.replace(second=0)) == minute_group_key("E1", when)
    assert minute_group_key("E1", when + timedelta(seconds=1)) != minute_group_key("E1", when)
    assert minute_group_key("E1", None) is None
    ist = timezone(timedelta(hours=5, minutes=30))
    assert minute_group_key("E1", when.astimezone(ist)) == "E1:202601020304"  # always UTC