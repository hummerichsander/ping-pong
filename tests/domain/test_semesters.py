from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.domain import semesters
from app.domain.semesters import Semester

SUMMER = (4, 1)
WINTER = (10, 1)


def sem(d: date) -> Semester:
    return semesters.semester_for(d, SUMMER, WINTER)


def test_summer_semester():
    s = sem(date(2027, 6, 15))
    assert s == Semester("2027S", "SoSe 27", date(2027, 4, 1), date(2027, 10, 1))


def test_winter_semester():
    s = sem(date(2026, 11, 3))
    assert s == Semester("2026W", "WiSe 26/27", date(2026, 10, 1), date(2027, 4, 1))


def test_winter_spans_year():
    s = sem(date(2027, 1, 15))
    assert s.key == "2026W"
    assert s.label == "WiSe 26/27"
    assert s.start == date(2026, 10, 1)
    assert s.end == date(2027, 4, 1)


def test_boundaries():
    assert sem(date(2027, 3, 31)).key == "2026W"
    assert sem(date(2027, 4, 1)).key == "2027S"
    assert sem(date(2027, 9, 30)).key == "2027S"
    assert sem(date(2027, 10, 1)).key == "2027W"
    assert sem(date(2026, 12, 31)).key == "2026W"
    assert sem(date(2027, 1, 1)).key == "2026W"


def test_label_across_century_and_pad():
    assert sem(date(2008, 5, 1)).label == "SoSe 08"
    assert sem(date(2008, 11, 1)).label == "WiSe 08/09"
    assert sem(date(2099, 11, 1)).label == "WiSe 99/00"


def test_configurable_boundaries():
    s = semesters.semester_for(date(2027, 3, 14), (3, 15), (9, 15))
    assert s == Semester("2026W", "WiSe 26/27", date(2026, 9, 15), date(2027, 3, 15))
    s = semesters.semester_for(date(2027, 3, 15), (3, 15), (9, 15))
    assert s == Semester("2027S", "SoSe 27", date(2027, 3, 15), date(2027, 9, 15))


def test_from_key():
    assert semesters.from_key("2027S", SUMMER, WINTER) == sem(date(2027, 5, 1))
    assert semesters.from_key("2026W", SUMMER, WINTER) == sem(date(2027, 1, 15))


@pytest.mark.parametrize(
    "key", ["", "2027", "2027X", "27S", "20277S", "abcdS", "2027s", "2027SS", "\uff12\uff10\uff12\uff17S"]
)
def test_from_key_invalid(key):
    with pytest.raises(ValueError):
        semesters.from_key(key, SUMMER, WINTER)


def test_previous():
    summer = sem(date(2027, 5, 1))
    winter = semesters.previous(summer, SUMMER, WINTER)
    assert winter.key == "2026W"
    assert semesters.previous(winter, SUMMER, WINTER).key == "2026S"
    assert semesters.previous(sem(date(2027, 11, 1)), SUMMER, WINTER).key == "2027S"


def test_previous_is_contiguous():
    s = sem(date(2030, 5, 1))
    p = semesters.previous(s, SUMMER, WINTER)
    assert p.end == s.start


def test_utc_bounds_summer_time():
    # Berlin is UTC+2 on 1 April 2027 (clocks changed on 28 March) and on 1 October
    start, end = semesters.utc_bounds(sem(date(2027, 5, 1)), ZoneInfo("Europe/Berlin"))
    assert start == datetime(2027, 3, 31, 22, 0)
    assert end == datetime(2027, 9, 30, 22, 0)
    assert start.tzinfo is None
    assert end.tzinfo is None


def test_utc_bounds_winter_semester_crosses_clock_change():
    start, end = semesters.utc_bounds(sem(date(2027, 1, 15)), ZoneInfo("Europe/Berlin"))
    assert start == datetime(2026, 9, 30, 22, 0)
    assert end == datetime(2027, 3, 31, 22, 0)


def test_utc_bounds_winter_time():
    s = Semester("x", "x", date(2027, 1, 15), date(2027, 2, 1))
    start, end = semesters.utc_bounds(s, ZoneInfo("Europe/Berlin"))
    assert start == datetime(2027, 1, 14, 23, 0)
    assert end == datetime(2027, 1, 31, 23, 0)


def test_utc_bounds_utc():
    start, end = semesters.utc_bounds(sem(date(2027, 5, 1)), ZoneInfo("UTC"))
    assert start == datetime(2027, 4, 1)
    assert end == datetime(2027, 10, 1)
