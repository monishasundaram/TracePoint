from app.utils.tz import is_valid_timezone


def test_valid_timezones():
    for name in ("UTC", "utc", "Asia/Kolkata", "America/New_York", "+05:30", "-08:00", "+00:00", " Europe/London "):
        assert is_valid_timezone(name), name


def test_invalid_timezones():
    for name in ("", "  ", "Mars/Olympus", "../etc/passwd", "+25:00", "+05:75", "05:30", "America", "x" * 300, "a\x00b"):
        assert not is_valid_timezone(name), name