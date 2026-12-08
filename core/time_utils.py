"""Time helpers (Asia/Karachi-aware)."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

PK_TZ = ZoneInfo("Asia/Karachi")


def now_pk() -> datetime:
    return datetime.now(PK_TZ)


def today_pk():
    return now_pk().date()


def to_pk_date(value) -> object | None:
    """Return Asia/Karachi calendar date for a datetime/string, else None."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            value = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        # Treat naive timestamps as UTC (storage convention) then convert to PK.
        value = value.replace(tzinfo=timezone.utc)
    try:
        return value.astimezone(PK_TZ).date()
    except Exception:
        return None


def publication_date(value):
    """Return verified publication date (PK) or None when unknown."""
    return to_pk_date(value)
