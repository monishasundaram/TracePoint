from __future__ import annotations


def like_pattern(q: str) -> str:
    """Escape LIKE wildcards in user input. Use with .ilike(pattern, escape='\\\\')."""
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"