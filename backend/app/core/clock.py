"""Clock used by the legacy timezone-naive PostgreSQL columns."""

from datetime import datetime, timezone


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
