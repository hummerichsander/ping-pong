"""The ledger rebuild: rating replay, counters, awards, ordering and idempotence."""

import random
import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import Match, Player, PlayerAward, RatingChange
from app.services.ledger import rebuild
from tests.factories import make_match, make_player

T0 = datetime(2026, 5, 4, 12, 0)


def snapshot(db) -> tuple[list, list, list]:
    """All derived rows as plain tuples, ordered, for equality checks."""
    changes = db.execute(
        select(
            RatingChange.match_id,
            RatingChange.player_id,
            RatingChange.rating_before,
            RatingChange.rating_after,
            RatingChange.k,
            RatingChange.won,
            RatingChange.played_at,
        ).order_by(RatingChange.match_id, RatingChange.player_id)
    ).all()
    awards = db.execute(
        select(PlayerAward.player_id, PlayerAward.code, PlayerAward.match_id, PlayerAward.earned_at).order_by(
            PlayerAward.player_id, PlayerAward.code
        )
    ).all()
    players = db.execute(
        select(
            Player.id,
            Player.rating,
            Player.matches_played,
            Player.wins,
            Player.losses,
            Player.streak,
            Player.best_streak,
        ).order_by(Player.id)
    ).all()
    return [tuple(r) for r in changes], [tuple(r) for r in awards], [tuple(r) for r in players]


def count_changes(db, *where) -> int:
    """Number of `RatingChange` rows matching `where`."""
    return db.scalar(select(func.count()).select_from(RatingChange).where(*where))


def test_empty_database(db, settings):
    rebuild(db, settings)
    assert db.scalars(select(RatingChange)).all() == []


def test_single_match_values(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, a, b, quick=(2, 0), played_at=T0)
    rebuild(db, settings)
    # Both new (K 40), equal ratings: E = 0.5, margin 1.15 for 2-0.
    assert a.rating == pytest.approx(1000 + 40 * 1.15 * 0.5)
    assert b.rating == pytest.approx(1000 - 40 * 1.15 * 0.5)
    assert (a.matches_played, a.wins, a.losses, a.streak, a.best_streak) == (1, 1, 0, 1, 1)
    assert (b.matches_played, b.wins, b.losses, b.streak, b.best_streak) == (1, 0, 1, -1, 0)
    rows = db.scalars(select(RatingChange).where(RatingChange.match_id == match.id)).all()
    assert {(r.player_id, r.k, r.won) for r in rows} == {(a.id, 40, True), (b.id, 40, False)}
    codes = {(x.player_id, x.code) for x in db.scalars(select(PlayerAward))}
    assert (a.id, "first_contact") in codes and (b.id, "first_contact") in codes


def test_rating_is_start_plus_sum_of_deltas(db, settings):
    players = [make_player(db, f"P{i}") for i in range(4)]
    rng = random.Random(1)
    for i in range(60):
        a, b = rng.sample(players, 2)
        make_match(
            db, a, b, quick=rng.choice([(2, 0), (2, 1), (0, 2), (1, 2)]), played_at=T0 + timedelta(hours=i)
        )
    rebuild(db, settings)
    for p in players:
        changes = db.scalars(select(RatingChange).where(RatingChange.player_id == p.id)).all()
        total = sum(c.rating_after - c.rating_before for c in changes)
        assert p.rating == pytest.approx(1000 + total)
        assert p.matches_played == len(changes)


def test_rebuild_twice_is_identical(db, settings):
    a, b, c = (make_player(db, n) for n in ("Ada", "Bob", "Cy"))
    make_match(db, a, b, games=[(11, 0), (11, 5)], played_at=T0)
    make_match(db, b, c, quick=(2, 1), played_at=T0 + timedelta(hours=1))
    make_match(db, c, a, quick=(0, 2), played_at=T0 + timedelta(hours=2))
    rebuild(db, settings)
    first = snapshot(db)
    rebuild(db, settings)
    db.expire_all()
    assert snapshot(db) == first
    assert len(first[0]) == 6


def test_backdated_reorders(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, a, b, quick=(2, 0), played_at=T0 + timedelta(days=1))
    rebuild(db, settings)
    before = a.rating
    early = make_match(db, b, a, quick=(2, 0), played_at=T0)
    rebuild(db, settings)
    first = db.scalars(select(RatingChange).where(RatingChange.match_id == early.id)).all()
    assert {r.rating_before for r in first} == {1000.0}
    ada = db.scalars(
        select(RatingChange).where(RatingChange.player_id == a.id).order_by(RatingChange.played_at)
    ).all()
    assert [c.won for c in ada] == [False, True]
    assert ada[1].rating_before == pytest.approx(ada[0].rating_after)
    assert a.rating != before


def test_void_and_reinstate_roundtrip(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, a, b, quick=(2, 0), played_at=T0)
    middle = make_match(db, b, a, quick=(2, 1), played_at=T0 + timedelta(hours=1))
    make_match(db, a, b, quick=(2, 0), played_at=T0 + timedelta(hours=2))
    rebuild(db, settings)
    full = snapshot(db)

    for status in ("void", "disputed"):
        middle.status = status
        rebuild(db, settings)
        assert count_changes(db) == 4
        assert count_changes(db, RatingChange.match_id == middle.id) == 0
        assert snapshot(db) != full
        middle.status = "active"
        rebuild(db, settings)
        db.expire_all()
        assert snapshot(db) == full


def test_all_matches_void_resets_players(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    m = make_match(db, a, b, quick=(2, 0), played_at=T0)
    rebuild(db, settings)
    m.status = "void"
    rebuild(db, settings)
    for p in (a, b):
        assert (p.rating, p.matches_played, p.wins, p.losses, p.streak, p.best_streak) == (
            1000.0,
            0,
            0,
            0,
            0,
            0,
        )
    assert db.scalars(select(PlayerAward)).all() == []


def test_tie_order(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    first = make_match(db, a, b, quick=(2, 0), played_at=T0)
    second = make_match(db, b, a, quick=(2, 0), played_at=T0)
    rebuild(db, settings)
    by_match = {r.match_id: r for r in db.scalars(select(RatingChange).where(RatingChange.player_id == a.id))}
    assert by_match[first.id].rating_before == 1000.0
    assert by_match[second.id].rating_before == pytest.approx(by_match[first.id].rating_after)


def test_deleted_player_counts(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, a, b, quick=(2, 0), played_at=T0)
    b.deleted_at = T0 + timedelta(days=1)
    b.password_hash = None
    b.display_name = "Former player"
    rebuild(db, settings)
    assert b.matches_played == 1
    assert b.rating < 1000
    assert a.rating > 1000


def test_streaks(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    results = [(2, 0), (2, 0), (2, 0), (0, 2), (0, 2), (2, 0)]
    for i, quick in enumerate(results):
        make_match(db, a, b, quick=quick, played_at=T0 + timedelta(hours=i))
    rebuild(db, settings)
    assert (a.streak, a.best_streak) == (1, 3)
    assert (b.streak, b.best_streak) == (-1, 2)


def test_awards_use_local_time_and_player_side(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    # 06:30 UTC on 4 May is 08:30 local (CEST): before 09:00, so Cosmic Dawn for both.
    make_match(db, a, b, games=[(5, 11), (11, 0), (13, 11)], played_at=datetime(2026, 5, 4, 6, 30))
    rebuild(db, settings)
    codes = {(x.player_id, x.code) for x in db.scalars(select(PlayerAward))}
    assert {(a.id, "cosmic_dawn"), (b.id, "cosmic_dawn")} <= codes
    assert {(a.id, c) for c in ("perfect_vacuum", "superposition", "phase_transition")} <= codes
    assert not any(pid == b.id and c in ("perfect_vacuum", "phase_transition") for pid, c in codes)


def test_quick_entry_ignores_game_awards(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, a, b, quick=(2, 0), played_at=T0)
    rebuild(db, settings)
    codes = {x.code for x in db.scalars(select(PlayerAward))}
    assert codes == {"first_contact"}


def test_does_not_commit(db, settings):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, a, b, quick=(2, 0), played_at=T0)
    db.commit()
    rebuild(db, settings)
    db.rollback()
    assert count_changes(db) == 0
    assert a.rating == 1000.0


def test_two_thousand_matches_under_three_seconds(db, settings):
    players = [make_player(db, f"P{i}") for i in range(40)]
    rng = random.Random(7)
    matches = []
    for i in range(2000):
        a, b = rng.sample(players, 2)
        ga, gb = rng.choice([(2, 0), (2, 1), (0, 2), (1, 2)])
        matches.append(
            Match(
                reporter_id=a.id,
                opponent_id=b.id,
                best_of=3,
                reporter_games=ga,
                opponent_games=gb,
                detailed=False,
                played_at=T0 + timedelta(minutes=30 * i),
            )
        )
    db.add_all(matches)
    db.commit()
    start = time.perf_counter()
    rebuild(db, settings)
    elapsed = time.perf_counter() - start
    db.commit()
    assert elapsed < 3
    assert count_changes(db) == 4000
