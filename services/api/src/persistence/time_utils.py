"""UTC helpers.

SQLite drops timezone information, so a value written as aware UTC comes back
naive. Every comparison in the approval workflow goes through `as_utc` so the
same code is correct on SQLite and PostgreSQL.
"""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def is_expired(expires_at: datetime | None, now: datetime | None = None) -> bool:
    if expires_at is None:
        return True
    return (as_utc(expires_at) or utcnow()) <= (now or utcnow())


def iso(value: datetime | None) -> str | None:
    dt = as_utc(value)
    return dt.isoformat().replace("+00:00", "Z") if dt else None
