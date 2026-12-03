from datetime import datetime, timezone

import pytest

from app.timeline_engine.timestamps import TimeConfig, parse_timestamp

UTC = timezone.utc


def utc(*args, micro=0):
    return datetime(*args, microsecond=micro, tzinfo=UTC)


def test_iso_with_explicit_zone_is_authoritative():
    p = parse_timestamp("2026-01-02T03:04:05Z")
    assert (p.status, p.utc, p.tz_basis, p.original_tz) == ("parsed", utc(2026, 1, 2, 3, 4, 5), "explicit_offset", "UTC")
    p = parse_timestamp("2026-01-02T08:34:05+05:30")
    assert p.utc == utc(2026, 1, 2, 3, 4, 5) and p.original_tz == "+05:30" and p.tz_basis == "explicit_offset"
    assert parse_timestamp("2026-01-02 03:04:05-0800").utc == utc(2026, 1, 2, 11, 4, 5)
    assert parse_timestamp("2026-01-02T03:04:05+05").utc == utc(2026, 1, 1, 22, 4, 5)
    # an explicit offset wins over a configured zone
    p = parse_timestamp("2026-01-02T03:04:05Z", TimeConfig(timezone="Asia/Kolkata"))
    assert p.utc == utc(2026, 1, 2, 3, 4, 5) and p.tz_basis == "explicit_offset"


def test_precision_levels():
    assert parse_timestamp("2026-01-02").precision == "day"
    assert parse_timestamp("2026-01-02T03:04Z").precision == "minute"
    assert parse_timestamp("2026-01-02T03:04:05Z").precision == "second"
    p = parse_timestamp("2026-01-02T03:04:05,123456789Z")
    assert p.precision == "subsecond" and p.utc == utc(2026, 1, 2, 3, 4, 5, micro=123456)


def test_naive_values_assume_utc_and_say_so():
    p = parse_timestamp("2026-01-02 03:04:05")
    assert p.status == "parsed" and p.utc == utc(2026, 1, 2, 3, 4, 5)
    assert p.tz_basis == "assumed_utc" and p.original_tz is None and "assumed" in p.note


def test_configured_zone_localises_naive_values():
    p = parse_timestamp("2026-01-02 08:30:00", TimeConfig(timezone="Asia/Kolkata"))
    assert p.utc == utc(2026, 1, 2, 3, 0, 0) and p.tz_basis == "configured" and p.original_tz == "Asia/Kolkata"
    assert parse_timestamp("2026-01-02 08:30:00", TimeConfig(timezone="+05:30")).utc == utc(2026, 1, 2, 3, 0, 0)
    assert parse_timestamp("2026-01-02 08:30:00", TimeConfig(timezone="UTC")).utc == utc(2026, 1, 2, 8, 30, 0)
    day = parse_timestamp("2026-01-02", TimeConfig(timezone="Asia/Kolkata"))
    assert day.utc == utc(2026, 1, 1, 18, 30, 0) and day.precision == "day"


def test_dst_gap_is_invalid_and_overlap_is_flagged_not_hidden():
    ny = TimeConfig(timezone="America/New_York")
    gap = parse_timestamp("2026-03-08 02:30:00", ny)  # clocks jump 02:00 -> 03:00
    assert gap.status == "invalid" and gap.utc is None and "does not exist" in gap.reason
    overlap = parse_timestamp("2026-11-01 01:30:00", ny)  # 01:00-02:00 happens twice
    assert overlap.status == "parsed" and overlap.utc == utc(2026, 11, 1, 5, 30, 0)  # first occurrence (EDT)
    assert "dst_overlap" in overlap.note
    normal = parse_timestamp("2026-07-01 12:00:00", ny)
    assert normal.utc == utc(2026, 7, 1, 16, 0, 0) and normal.note is None
    assert parse_timestamp("2026-03-08 03:30:00", ny).utc == utc(2026, 3, 8, 7, 30, 0)


def test_epoch_values():
    expected = datetime.fromtimestamp(1767323045, UTC)
    p = parse_timestamp("1767323045")
    assert p.utc == expected and p.tz_basis == "explicit_offset" and p.original_tz == "UTC"
    assert parse_timestamp(1767323045).utc == expected
    ms = parse_timestamp("1767323045123")
    assert ms.utc == expected.replace(microsecond=123000) and ms.precision == "subsecond"
    assert parse_timestamp(1767323045.5).utc == expected.replace(microsecond=500000)
    assert parse_timestamp("1767323045.25").precision == "subsecond"


def test_epoch_unit_override_and_unit_guessing_limits():
    assert parse_timestamp("86400").status == "invalid"  # too small to guess as seconds
    assert parse_timestamp("20260102").status == "invalid"  # compact dates are not supported
    assert parse_timestamp("86400", TimeConfig(epoch_unit="s")).utc == utc(1970, 1, 2)
    assert parse_timestamp("86400000", TimeConfig(epoch_unit="ms")).utc == utc(1970, 1, 2)
    assert parse_timestamp("1767323045", TimeConfig(epoch_unit="ms")).utc.year == 1970
    assert parse_timestamp("99999999999999", TimeConfig(epoch_unit="s")).status == "invalid"


def test_slash_dates_are_ambiguous_until_the_order_is_configured():
    p = parse_timestamp("03/04/2026")
    assert p.status == "ambiguous" and p.utc is None and "date_order" in p.reason
    assert parse_timestamp("03/04/2026", TimeConfig(date_order="dmy")).utc == utc(2026, 4, 3)
    assert parse_timestamp("03/04/2026", TimeConfig(date_order="mdy")).utc == utc(2026, 3, 4)
    assert parse_timestamp("05/05/2026").utc == utc(2026, 5, 5)  # same either way


def test_unambiguous_slash_dates_need_no_configuration_but_conflicts_are_caught():
    assert parse_timestamp("13/04/2026").utc == utc(2026, 4, 13)
    assert parse_timestamp("04/13/2026").utc == utc(2026, 4, 13)
    assert parse_timestamp("13/04/2026", TimeConfig(date_order="mdy")).status == "invalid"
    assert parse_timestamp("04/13/2026", TimeConfig(date_order="dmy")).status == "invalid"
    assert parse_timestamp("45/60/2026").status == "invalid"
    assert parse_timestamp("13/14/2026").status == "invalid"


def test_two_digit_years_are_never_guessed():
    p = parse_timestamp("03/04/26", TimeConfig(date_order="dmy"))
    assert p.status == "ambiguous" and "century" in p.reason


def test_ymd_slash_and_twelve_hour_clock():
    assert parse_timestamp("2026/04/13 03:04:05").utc == utc(2026, 4, 13, 3, 4, 5)
    assert parse_timestamp("12/31/2026 12:00 AM").utc == utc(2026, 12, 31, 0, 0)
    assert parse_timestamp("12/31/2026 12:30 PM").utc == utc(2026, 12, 31, 12, 30)
    assert parse_timestamp("12/31/2026 11:59:59 PM").utc == utc(2026, 12, 31, 23, 59, 59)
    assert parse_timestamp("12/31/2026 13:00 PM").status == "invalid"
    assert parse_timestamp("31/12/2026 23:59:59 +0100").utc == utc(2026, 12, 31, 22, 59, 59)


def test_textual_dates():
    assert parse_timestamp("02 Jan 2026 03:04:05").utc == utc(2026, 1, 2, 3, 4, 5)
    assert parse_timestamp("Jan 2, 2026 3:04 PM").utc == utc(2026, 1, 2, 15, 4)
    assert parse_timestamp("02-Jan-2026 03:04:05 UTC").tz_basis == "explicit_offset"
    assert parse_timestamp("March 5, 2026").precision == "day"
    assert parse_timestamp("5 Sept 2026").utc == utc(2026, 9, 5)
    assert parse_timestamp("5 Foo 2026").status == "invalid"
    assert parse_timestamp("5 Ma 2026").status == "invalid"


def test_syslog_needs_a_year():
    p = parse_timestamp("Jan  5 03:04:05")
    assert p.status == "ambiguous" and "assume_year" in p.reason
    assert parse_timestamp("Jan  5 03:04:05", TimeConfig(assume_year=2026)).utc == utc(2026, 1, 5, 3, 4, 5)
    assert parse_timestamp("Feb 29 10:00:00", TimeConfig(assume_year=2026)).status == "invalid"
    assert parse_timestamp("Feb 29 10:00:00", TimeConfig(assume_year=2028)).utc == utc(2028, 2, 29, 10, 0)


def test_invalid_values_report_why():
    for bad in ("2026-02-30", "2026-13-01", "2026-01-02T25:00:00", "2026-01-02T03:04:60Z",
                "hello", "1850-01-01", "2026-01-02T03:04:05+25:00", "x" * 65, "1.2.3.4"):
        p = parse_timestamp(bad)
        assert p.status == "invalid" and p.utc is None and p.reason, bad
    assert parse_timestamp(True).status == "invalid"
    assert parse_timestamp(float("nan")).status == "invalid"
    assert parse_timestamp([1]).status == "invalid"


def test_missing_values():
    for empty in (None, "", "   ", "\t"):
        p = parse_timestamp(empty)
        assert p.status == "missing" and p.utc is None


def test_the_same_instant_written_four_ways_is_equal():
    kolkata = TimeConfig(timezone="Asia/Kolkata")
    instants = {
        parse_timestamp("2026-01-02T03:00:00Z").utc,
        parse_timestamp("2026-01-02T08:30:00+05:30").utc,
        parse_timestamp("2026-01-02 08:30:00", kolkata).utc,
        parse_timestamp(int(utc(2026, 1, 2, 3).timestamp())).utc,
    }
    assert len(instants) == 1


def test_result_invariants_hold_for_every_input():
    cfg = TimeConfig(date_order="dmy", assume_year=2026)
    samples = ["", None, "2026-01-02", "03/04/2026", "Jan 5 03:04:05", "garbage", "1767323045", 5, 2.5,
               "2026-02-30", "02 Jan 2026", "12/31/2026 1:00 PM", True, "2026-01-02T03:04:05+05:30"]
    for s in samples:
        for config in (cfg, TimeConfig()):
            p = parse_timestamp(s, config)
            assert (p.status == "parsed") == (p.utc is not None), s
            if p.utc is not None:
                assert p.utc.tzinfo is not None and p.utc.utcoffset().total_seconds() == 0, s
                assert p.tz_basis != "none", s
            else:
                assert p.tz_basis == "none" and (p.reason is not None), s


def test_config_validation():
    for kwargs in ({"timezone": "Mars/Olympus"}, {"date_order": "ydm"}, {"epoch_unit": "us"}, {"assume_year": 1800}):
        with pytest.raises(ValueError):
            TimeConfig(**kwargs)
    cfg = TimeConfig.from_mapping({"timezone": "UTC", "date_order": None, "epoch_unit": "s", "title_field": "x"})
    assert cfg.timezone == "UTC" and cfg.epoch_unit == "s"