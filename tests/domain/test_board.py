"""The board's rules on local time: lines, windows, day end and the way a post says when."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.domain import board
from app.domain.board import BoardError

BERLIN = ZoneInfo("Europe/Berlin")


def local(*args) -> datetime:
    return datetime(*args, tzinfo=BERLIN)


def utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(tzinfo=None)


NOW = local(2026, 12, 8, 14, 0)


def test_day_end_ordinary_day():
    assert utc(board.day_end(local(2026, 12, 8, 14, 0))) == datetime(2026, 12, 8, 23, 0)


def test_day_end_spring_forward():
    """The day has 23 hours: midnight after it is 22:00 UTC, not 23:00."""
    assert utc(board.day_end(local(2026, 3, 29, 1, 30))) == datetime(2026, 3, 29, 22, 0)


def test_day_end_fall_back():
    """The day has 25 hours: midnight after it is 23:00 UTC, and 22:00 UTC is only 00:00 on the clock."""
    assert utc(board.day_end(local(2026, 10, 25, 1, 30))) == datetime(2026, 10, 25, 23, 0)


def test_clean_line():
    assert board.clean_line("  a \n\t b   c ", 10, "note") == "a b c"
    assert board.clean_line("   \n ", 10, "note") is None
    assert board.clean_line(None, 10, "note") is None
    assert board.clean_line("x" * 10, 10, "note") == "x" * 10
    with pytest.raises(BoardError, match="At most 10 characters.") as error:
        board.clean_line("x" * 11, 10, "note")
    assert error.value.field == "note"


@pytest.mark.parametrize("text, expected", [("00:00", (0, 0)), ("19:05", (19, 5)), (" 23:59 ", (23, 59))])
def test_parse_time_accepts_hh_mm(text, expected):
    parsed = board.parse_time(text)
    assert (parsed.hour, parsed.minute) == expected


@pytest.mark.parametrize("text", ["24:00", "7pm", "7:00", "19:60", "19.30", "", "  ", None, "19:30:00"])
def test_parse_time_refuses_the_rest(text):
    assert board.parse_time(text) is None


def test_window_now_runs_to_midnight():
    starts, ends = board.window(NOW, "now", None, None)
    assert starts is None
    assert utc(ends) == datetime(2026, 12, 8, 23, 0)


def test_window_later_without_end_runs_to_midnight():
    starts, ends = board.window(NOW, "later", "16:00", "")
    assert utc(starts) == datetime(2026, 12, 8, 15, 0)
    assert utc(ends) == datetime(2026, 12, 8, 23, 0)


def test_window_later_with_end_and_a_start_in_the_past():
    starts, ends = board.window(NOW, "later", "09:00", "17:30")
    assert (utc(starts), utc(ends)) == (datetime(2026, 12, 8, 8, 0), datetime(2026, 12, 8, 16, 30))


def test_window_rules():
    def refused(when, start, until):
        with pytest.raises(BoardError) as error:
            board.window(NOW, when, start, until)
        return error.value.args[0], error.value.field

    assert refused("later", "", None) == ("Pick a start time.", "start")
    assert refused("later", "7pm", None) == ("Pick a start time.", "start")
    assert refused("later", "24:00", "") == ("Pick a start time.", "start")
    assert refused("later", "16:00", "7pm") == ("Pick an end time, or leave it empty.", "until")
    assert refused("later", "16:00", "24:00") == ("Pick an end time, or leave it empty.", "until")
    assert refused("later", "16:00", "15:00") == ("The end must be after the start.", "until")
    assert refused("later", "16:00", "16:00") == ("The end must be after the start.", "until")
    assert refused("later", "10:00", "13:59") == ("That time is already over today.", "until")
    assert refused("later", "10:00", "14:00") == ("That time is already over today.", "until")
    assert refused("tomorrow", "16:00", None) == ("Pick now or a time.", None)
    assert refused("", None, None) == ("Pick now or a time.", None)


def test_window_follows_fold_zero_on_a_repeated_time():
    """02:30 happens twice on 25 Oct 2026; fold 0 is the first, still on summer time (00:30 UTC)."""
    now = local(2026, 10, 25, 1, 0)
    starts, ends = board.window(now, "later", "02:30", "")
    assert utc(starts) == datetime(2026, 10, 25, 0, 30)
    assert utc(ends) == datetime(2026, 10, 25, 23, 0)


def test_window_compares_in_utc_across_the_clock_change():
    """At 02:05 CET (01:05 UTC, the second pass of 25 Oct) an end of 02:10 means 02:10 CEST (00:10 UTC): over
    already, although 02:10 is later than 02:05 on the clock."""
    now = datetime(2026, 10, 25, 1, 5, tzinfo=UTC).astimezone(BERLIN)
    with pytest.raises(BoardError, match="already over"):
        board.window(now, "later", "01:00", "02:10")


def test_when_text():
    def text(starts, ends, now=NOW):
        return board.when_text(starts, ends, now)

    midnight = local(2026, 12, 9, 0, 0)
    assert text(None, midnight) == "Now"
    assert text(local(2026, 12, 8, 16, 0), local(2026, 12, 8, 17, 30)) == "16:00–17:30"
    assert text(local(2026, 12, 8, 16, 0), midnight) == "From 16:00"
    assert text(local(2026, 12, 8, 13, 0), local(2026, 12, 8, 17, 30)) == "Now, until 17:30"
    assert text(local(2026, 12, 8, 13, 0), midnight) == "Now"
    assert text(local(2026, 12, 8, 14, 0), midnight) == "Now"
