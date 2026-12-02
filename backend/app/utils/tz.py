from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_OFFSET = re.compile(r"^([+-])(\d{2}):(\d{2})$")


def is_valid_timezone(name: str) -> bool:
    """Accepts 'UTC', a fixed offset such as '+05:30', or an IANA name such as 'Asia/Kolkata'.

    IANA names need the `tzdata` package on Windows (it has no system time-zone database)."""
    name = name.strip()
    if not name:
        return False
    if name.upper() == "UTC":
        return True
    match = _OFFSET.match(name)
    if match:
        return int(match.group(2)) <= 14 and int(match.group(3)) < 60
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False