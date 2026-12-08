"""Rules of the "Up for a game?" board on local time: text lines, windows, day end. Pure; see docs/spec.md."""

import re
from datetime import UTC, datetime, time, timedelta

NOTE_MAX = 140
CONTACT_MAX = 100
_TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


class BoardError(ValueError):
    """A refused board form; the message is meant for the person who sent it.

    `field` names the form field the message concerns (`"start"`, `"until"`, `"note"`, `"contact"`, `"gone"`),
    or None.
    """

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


def clean_line(text: str | None, limit: int, field: str) -> str | None:
    """Trim `text` and make runs of whitespace (line breaks too) one space; empty gives None.

    Raises `BoardError` on `field` when more than `limit` characters are left.
    """
    line = " ".join((text or "").split())
    if not line:
        return None
    if len(line) > limit:
        raise BoardError(f"At most {limit} characters.", field)
    return line


def parse_time(text: str | None) -> time | None:
    """A time of day written exactly `HH:MM` (00:00 to 23:59), or None for anything else."""
    found = _TIME.fullmatch((text or "").strip())
    return time(int(found[1]), int(found[2])) if found else None


def day_end(now: datetime) -> datetime:
    """The next local midnight after `now` (aware), by calendar date, so 23- and 25-hour days work out."""
    return datetime.combine(now.date() + timedelta(days=1), time(0), tzinfo=now.tzinfo)


def _utc(moment: datetime) -> datetime:
    """`moment` in UTC. Aware datetimes sharing one `tzinfo` compare by wall clock, so compare in UTC."""
    return moment.astimezone(UTC)


def window(
    now: datetime, when: str, start: str | None, until: str | None
) -> tuple[datetime | None, datetime]:
    """The (start, end) of a post made at `now` (aware, local): `when` is `"now"` or `"later"`.

    "Now" starts at None and ends at the next local midnight. "Later" needs a start `HH:MM` today; an empty
    end means the rest of the day. Times are today's wall times (a skipped or repeated time follows fold 0). A
    start in the past is fine; the end must be after the start and still ahead. Raises `BoardError`.
    """
    if when == "now":
        return None, day_end(now)
    if when != "later":
        raise BoardError("Pick now or a time.")
    start_time = parse_time(start)
    if start_time is None:
        raise BoardError("Pick a start time.", "start")
    starts = datetime.combine(now.date(), start_time, tzinfo=now.tzinfo)
    if not (until or "").strip():
        return starts, day_end(now)
    until_time = parse_time(until)
    if until_time is None:
        raise BoardError("Pick an end time, or leave it empty.", "until")
    ends = datetime.combine(now.date(), until_time, tzinfo=now.tzinfo)
    if _utc(ends) <= _utc(starts):
        raise BoardError("The end must be after the start.", "until")
    if _utc(ends) <= _utc(now):
        raise BoardError("That time is already over today.", "until")
    return starts, ends


def when_text(starts: datetime | None, ends: datetime, now: datetime) -> str:
    """How a post says when, from aware local datetimes: "Now", "16:00–17:30", "From 16:00", and once its
    window has started "Now, until 17:30" or "Now". An end at local midnight is the end of the day."""
    open_end = ends.hour == 0 and ends.minute == 0
    until = None if open_end else ends.strftime("%H:%M")
    if starts is None or _utc(starts) <= _utc(now):
        return "Now" if until is None else f"Now, until {until}"
    begin = starts.strftime("%H:%M")
    return f"From {begin}" if until is None else f"{begin}–{until}"
