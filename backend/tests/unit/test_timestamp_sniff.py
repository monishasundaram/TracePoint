from app.processors.timestamp_sniff import classify_timestamp, summarize_timestamp_values


def kind(v):
    c = classify_timestamp(v)
    return None if c is None else (c.kind, c.has_timezone, c.ambiguous)


def test_iso_variants():
    assert kind("2026-01-02T03:04:05Z") == ("iso8601", True, False)
    assert kind("2026-01-02 03:04:05+05:30") == ("iso8601", True, False)
    assert kind("2026-01-02T03:04:05.123456") == ("iso8601", False, False)
    assert kind("2026-01-02") == ("iso8601", False, False)
    assert kind("2026-13-02") is None and kind("2026-01-45") is None


def test_epoch_values_in_plausible_range_only():
    assert kind("1767323045") == ("epoch_seconds", True, False)
    assert kind(1767323045) == ("epoch_seconds", True, False)
    assert kind("1767323045123") == ("epoch_millis", True, False)
    assert kind("12345") is None and kind("1234567890123456") is None
    assert kind("9999999999") is None  # year 2286: outside the plausible window
    assert kind(True) is None and kind(None) is None


def test_slash_dates_flag_ambiguity_instead_of_guessing():
    assert kind("03/04/2026") == ("slash_date", False, True)
    assert kind("13/04/2026") == ("slash_date_dmy", False, False)
    assert kind("04/13/2026") == ("slash_date_mdy", False, False)
    assert kind("05/05/2026") == ("slash_date", False, False)  # same either way
    assert kind("31/12/2026 23:59:59") == ("slash_date_dmy", False, False)
    assert kind("12/31/2026 11:59 PM") == ("slash_date_mdy", False, False)
    assert kind("2026/04/13") == ("ymd_slash", False, False)
    assert kind("45/60/2026") is None


def test_textual_and_syslog_formats():
    assert kind("02 Jan 2026 03:04:05")[0] == "textual_date"
    assert kind("Jan 2, 2026 3:04 PM")[0] == "textual_date"
    assert kind("02-Jan-2026 03:04:05 UTC") == ("textual_date", True, False)
    assert kind("Jan  5 03:04:05") == ("syslog_no_year", False, True)


def test_non_timestamps_rejected():
    for v in ("hello", "", "   ", "1.2.3.4", "alice@example.com", "x" * 100, 3.5, {}, []):
        assert kind(v) is None, v


def test_column_summary_requires_dominant_kind():
    good = ["2026-01-01T00:00:00Z"] * 9 + ["not a date"]
    s = summarize_timestamp_values(good)
    assert s["kind"] == "iso8601" and s["confidence"] == 0.9 and s["timezone_info"] == "explicit"
    assert summarize_timestamp_values(["a", "b", "c", "2026-01-01"]) is None
    assert summarize_timestamp_values([]) is None and summarize_timestamp_values(["", None]) is None


def test_column_summary_reports_mixed_timezones_and_ambiguity():
    mixed = summarize_timestamp_values(["2026-01-01T00:00:00Z", "2026-01-01T00:00:00"])
    assert mixed["timezone_info"] == "mixed"
    amb = summarize_timestamp_values(["03/04/2026", "05/06/2026"])
    assert amb["ambiguous"] is True and amb["kind"] == "slash_date"
    epoch = summarize_timestamp_values([1767323045, 1767323046])
    assert epoch["kind"] == "epoch_seconds" and epoch["timezone_info"] == "explicit"