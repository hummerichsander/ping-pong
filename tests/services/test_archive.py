"""The semester archive: past semesters and their final tables, computed from the rating changes."""

from datetime import datetime

from app.domain import semesters
from app.models import RatingChange
from app.services import queries
from app.services.ledger import rebuild
from tests.factories import make_match, make_player

WISE_25 = "2025W"  # 1 Oct 2025 to 31 Mar 2026
NOW = datetime(2026, 12, 7, 12, 0)  # inside WiSe 26/27


def wise_25(settings):
    return semesters.from_key(WISE_25, settings.summer_start, settings.winter_start)


def play(db, a, b, when, n=1, **kwargs):
    for i in range(n):
        make_match(db, a, b, played_at=when.replace(minute=i), **kwargs)


def test_archive_ranks_by_rating_after_last_match_before_end(db, settings):
    ada, bob, cy = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Cy")
    play(db, ada, bob, datetime(2025, 11, 3, 14), n=3)
    play(db, bob, cy, datetime(2026, 2, 3, 14), n=2)
    play(db, cy, ada, datetime(2026, 5, 4, 14), n=4)  # after the semester: must not count
    rebuild(db, settings)
    db.commit()

    result = queries.archive(db, settings, wise_25(settings))

    last_before_end = {}
    for c in db.query(RatingChange).order_by(RatingChange.played_at, RatingChange.match_id):
        if c.played_at < datetime(2026, 3, 31, 22):
            last_before_end[c.player_id] = c.rating_after
    assert [(r.player.id, r.rating) for r in result.table] == sorted(
        last_before_end.items(), key=lambda kv: -kv[1]
    )
    assert [r.rank for r in result.table] == [1, 2, 3]
    assert {r.player.id for r in result.table} == {ada.id, bob.id, cy.id}
    # The later matches changed the live ratings, but not the archive.
    assert any(abs(r.rating - r.player.rating) > 1 for r in result.table)
    assert result.matches == 5


def test_archive_excludes_later(db, settings):
    ada, bob, late = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Late")
    play(db, ada, bob, datetime(2025, 11, 3, 14), n=2)
    play(db, late, ada, datetime(2026, 4, 20, 14), n=2)  # Late's first match is after the semester
    rebuild(db, settings)
    db.commit()

    result = queries.archive(db, settings, wise_25(settings))

    assert {r.player.id for r in result.table} == {ada.id, bob.id}
    assert late.id not in {r.player.id for r in result.gainers}


def test_archive_gain_leaderboard_and_carry_over(db, settings):
    ada, bob, cy = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Cy")
    play(db, ada, bob, datetime(2025, 9, 20, 14), n=3)  # the semester before
    play(db, cy, bob, datetime(2025, 11, 3, 14), n=2)
    rebuild(db, settings)
    db.commit()

    result = queries.archive(db, settings, wise_25(settings))

    assert [r.player.id for r in result.gainers] == [cy.id, bob.id]
    by_id = {r.player.id: r for r in result.table}
    assert by_id[ada.id].matches == 0 and by_id[ada.id].gain == 0.0  # in the table, not a gainer
    assert ada.id not in {r.player.id for r in result.gainers}
    assert by_id[cy.id].gain > 0 > by_id[bob.id].gain
    assert (by_id[cy.id].wins, by_id[cy.id].losses) == (2, 0)
    assert [r.rank for r in result.gainers] == [1, 2]


def test_archive_skips_deleted_players(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    play(db, ada, bob, datetime(2025, 11, 3, 14), n=2)
    rebuild(db, settings)
    bob.deleted_at = datetime(2026, 1, 1)
    db.commit()

    result = queries.archive(db, settings, wise_25(settings))

    assert [r.player.id for r in result.table] == [ada.id]


def test_past_semesters_lists_from_first_match_to_before_current(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    play(db, ada, bob, datetime(2025, 11, 3, 14), n=2)
    play(db, bob, ada, datetime(2026, 6, 3, 14), n=1)
    rebuild(db, settings)
    db.commit()

    past = queries.past_semesters(db, settings, now=NOW)

    assert [s.semester.key for s in past] == ["2026S", "2025W"]
    assert [(s.matches, s.players) for s in past] == [(1, 2), (2, 2)]


def test_past_semesters_empty(db, settings):
    assert queries.past_semesters(db, settings, now=NOW) == []
