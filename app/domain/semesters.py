"""Heidelberg semesters as views over dates. See docs/spec.md, section Semesters."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo

MonthDay = tuple[int, int]


@dataclass(frozen=True)
class Semester:
    """A semester: `start` is inclusive, `end` exclusive, both local dates."""

    key: str
    label: str
    start: date
    end: date


def _build(year: int, winter: bool, summer_start: MonthDay, winter_start: MonthDay) -> Semester:
    if winter:
        start = date(year, *winter_start)
        end = date(year + 1, *summer_start)
        key = f"{year}W"
        label = f"WiSe {year % 100:02d}/{(year + 1) % 100:02d}"
    else:
        start = date(year, *summer_start)
        end = date(year, *winter_start)
        key = f"{year}S"
        label = f"SoSe {year % 100:02d}"
    return Semester(key, label, start, end)


def semester_for(d: date, summer_start: MonthDay, winter_start: MonthDay) -> Semester:
    """The semester a local date falls in. January to March belong to the previous year's winter."""
    if d >= date(d.year, *winter_start):
        return _build(d.year, True, summer_start, winter_start)
    if d >= date(d.year, *summer_start):
        return _build(d.year, False, summer_start, winter_start)
    return _build(d.year - 1, True, summer_start, winter_start)


def from_key(key: str, summer_start: MonthDay, winter_start: MonthDay) -> Semester:
    """The semester for a key such as `2027S` or `2026W`; raises `ValueError` for anything else."""
    if len(key) != 5 or not (key[:4].isascii() and key[:4].isdigit()) or key[4] not in "SW":
        raise ValueError(f"Not a semester key: {key!r}")
    return _build(int(key[:4]), key[4] == "W", summer_start, winter_start)


def previous(sem: Semester, summer_start: MonthDay, winter_start: MonthDay) -> Semester:
    """The semester that ended the day `sem` started."""
    return semester_for(sem.start - timedelta(days=1), summer_start, winter_start)


def utc_bounds(sem: Semester, tz: tzinfo) -> tuple[datetime, datetime]:
    """Start and end of `sem` as naive UTC datetimes: local midnight of `start` and of `end`."""

    def to_utc(d: date) -> datetime:
        return datetime(d.year, d.month, d.day, tzinfo=tz).astimezone(UTC).replace(tzinfo=None)

    return to_utc(sem.start), to_utc(sem.end)
