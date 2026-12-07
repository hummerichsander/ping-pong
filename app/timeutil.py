"""Time helpers: the database stores naive UTC, everything local goes through these functions."""

from datetime import UTC, date, datetime

from app.config import Settings


def utcnow() -> datetime:
    """Current time as a naive UTC datetime."""
    return datetime.now(UTC).replace(tzinfo=None)


def to_local(dt: datetime, settings: Settings) -> datetime:
    """Convert a naive UTC datetime to an aware datetime in the configured time zone."""
    return dt.replace(tzinfo=UTC).astimezone(settings.tzinfo)


def from_local(dt_local: datetime, settings: Settings) -> datetime:
    """Convert a local datetime (naive means local wall time) to naive UTC."""
    if dt_local.tzinfo is None:
        dt_local = dt_local.replace(tzinfo=settings.tzinfo)
    return dt_local.astimezone(UTC).replace(tzinfo=None)


def local_today(settings: Settings) -> date:
    """Today's date in the configured time zone."""
    return datetime.now(settings.tzinfo).date()
