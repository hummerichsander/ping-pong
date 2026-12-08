"""Match writes, permission checks and the preview."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models import Game, Match, PlayerAward, RatingChange
from app.services import matches as svc
from app.services.matches import MatchError
from app.timeutil import to_local, utcnow
from tests.factories import make_player

WIN_2_1 = [(11, 5), (9, 11), (11, 7)]


@pytest.fixture
def people(db, settings):
    """Reporter `ann`, opponent `bob`, bystander `cy` and admin `root`, committed."""
    ann, bob, cy = (make_player(db, n) for n in ("Ann", "Bob", "Cy"))
    root = make_player(db, "Root", admin=True)
    db.commit()
    return ann, bob, cy, root


def _local(settings, delta: timedelta):
    return to_local(utcnow() + delta, settings)


def _record(db, settings, ann, bob, **kwargs):
    if "games" not in kwargs:
        kwargs.setdefault("quick", (2, 0))
    return svc.record_match(db, settings, ann, bob.id, 3, **kwargs)


def _age(db, match, age: timedelta):
    """Pretend the match was saved `age` ago."""
    match.created_at = utcnow() - age
    db.commit()


def test_record_quick_updates_ratings(db, settings, people):
    ann, bob, *_ = people
    match = _record(db, settings, ann, bob)
    assert (match.reporter_games, match.opponent_games, match.detailed, match.status) == (
        2,
        0,
        False,
        "active",
    )
    assert ann.rating > 1000 > bob.rating
    assert ann.matches_played == bob.matches_played == 1
    assert db.scalar(select(func.count()).select_from(RatingChange)) == 2
    assert match.id is not None and not match.games


def test_record_detailed_stores_games(db, settings, people):
    ann, bob, *_ = people
    match = _record(db, settings, ann, bob, games=WIN_2_1)
    assert (match.reporter_games, match.opponent_games, match.detailed) == (2, 1, True)
    assert [(g.number, g.reporter_points, g.opponent_points) for g in match.games] == [
        (1, 11, 5),
        (2, 9, 11),
        (3, 11, 7),
    ]


def test_record_keeps_best_of_and_created_at(db, settings, people):
    ann, bob, *_ = people
    match = svc.record_match(db, settings, ann, bob.id, 5, quick=(3, 2))
    assert match.best_of == 5
    assert utcnow() - match.created_at < timedelta(seconds=5)
    assert match.played_at == match.created_at


def test_record_opponent_wins(db, settings, people):
    ann, bob, *_ = people
    _record(db, settings, ann, bob, quick=(0, 2))
    assert bob.rating > 1000 > ann.rating
    assert (ann.losses, bob.wins) == (1, 1)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"quick": (1, 1)},
        {"quick": (3, 0)},
        {"games": [(11, 5)]},
        {"games": [(11, 10), (11, 5)]},
        {"quick": None},
        {"games": WIN_2_1, "quick": (2, 1)},
    ],
)
def test_record_refuses_bad_scores(db, settings, people, kwargs):
    ann, bob, *_ = people
    with pytest.raises(MatchError):
        _record(db, settings, ann, bob, **kwargs)
    assert db.scalar(select(func.count()).select_from(Match)) == 0


def test_record_refuses_bad_format(db, settings, people):
    ann, bob, *_ = people
    with pytest.raises(MatchError, match="Best of 7"):
        svc.record_match(db, settings, ann, bob.id, 7, quick=(4, 0))


def test_record_refuses_wrong_opponents(db, settings, people):
    ann, bob, *_ = people
    with pytest.raises(MatchError, match="yourself"):
        svc.record_match(db, settings, ann, ann.id, 3, quick=(2, 0))
    with pytest.raises(MatchError, match="doesn't exist"):
        svc.record_match(db, settings, ann, 9999, 3, quick=(2, 0))
    bob.deleted_at = utcnow()
    db.commit()
    with pytest.raises(MatchError, match="doesn't exist"):
        _record(db, settings, ann, bob)
    ann.deleted_at = utcnow()
    with pytest.raises(MatchError, match="deleted"):
        _record(db, settings, ann, people[2])


def test_played_at_window(db, settings, people):
    ann, bob, *_ = people
    day = timedelta(days=1)
    with pytest.raises(MatchError, match="7 days"):
        _record(db, settings, ann, bob, played_local=_local(settings, -7 * day - timedelta(minutes=1)))
    with pytest.raises(MatchError, match="future"):
        _record(db, settings, ann, bob, played_local=_local(settings, timedelta(minutes=1)))
    assert db.scalar(select(func.count()).select_from(Match)) == 0

    when = _local(settings, -7 * day + timedelta(minutes=1))
    match = _record(db, settings, ann, bob, played_local=when)
    assert utcnow() - match.played_at > 6 * day


def test_played_local_is_local_wall_time(db, settings, people):
    ann, bob, *_ = people
    local = to_local(utcnow() - timedelta(days=2), settings).replace(tzinfo=None, microsecond=0)
    match = _record(db, settings, ann, bob, played_local=local)
    assert to_local(match.played_at, settings).replace(tzinfo=None) == local


def test_backdated_match_is_replayed_in_order(db, settings, people):
    ann, bob, cy, _ = people
    _record(db, settings, ann, bob)
    _record(db, settings, cy, bob, played_local=_local(settings, -timedelta(days=3)))
    changes = db.scalars(
        select(RatingChange).where(RatingChange.player_id == bob.id).order_by(RatingChange.played_at)
    )
    assert [c.rating_before for c in changes][0] == 1000.0


def test_withdraw_by_reporter_restores_ratings(db, settings, people):
    ann, bob, *_ = people
    match = _record(db, settings, ann, bob)
    svc.withdraw(db, settings, match, ann)
    assert match.status == "void" and match.status_changed_by_id == ann.id and match.status_changed_at
    assert (ann.rating, bob.rating, ann.matches_played) == (1000.0, 1000.0, 0)
    assert db.scalar(select(func.count()).select_from(RatingChange)) == 0


def test_withdraw_from_disputed(db, settings, people):
    ann, bob, *_ = people
    match = _record(db, settings, ann, bob)
    svc.dispute(db, settings, match, bob, "Wrong score")
    svc.withdraw(db, settings, match, ann)
    assert match.status == "void"


def test_withdraw_refused_cases(db, settings, people):
    ann, bob, cy, _ = people
    match = _record(db, settings, ann, bob)
    with pytest.raises(MatchError):
        svc.withdraw(db, settings, match, bob)
    _age(db, match, timedelta(hours=48, seconds=1))
    with pytest.raises(MatchError, match="48 hours"):
        svc.withdraw(db, settings, match, ann)
    assert match.status == "active"

    fresh = _record(db, settings, ann, bob)
    svc.withdraw(db, settings, fresh, ann)
    with pytest.raises(MatchError, match="already"):
        svc.withdraw(db, settings, fresh, ann)


def test_dispute_removes_match_from_ratings(db, settings, people):
    ann, bob, *_ = people
    match = _record(db, settings, ann, bob)
    svc.dispute(db, settings, match, bob, "  Score was 2-1  ")
    assert (match.status, match.dispute_reason, match.status_changed_by_id) == (
        "disputed",
        "Score was 2-1",
        bob.id,
    )
    assert (ann.rating, bob.rating) == (1000.0, 1000.0)


def test_dispute_window(db, settings, people):
    ann, bob, *_ = people
    late = _record(db, settings, ann, bob)
    _age(db, late, timedelta(hours=48, seconds=1))
    with pytest.raises(MatchError, match="48 hours"):
        svc.dispute(db, settings, late, bob, "too late")
    assert late.status == "active"

    in_time = _record(db, settings, ann, bob)
    _age(db, in_time, timedelta(hours=47, minutes=59))
    svc.dispute(db, settings, in_time, bob, "just in time")
    assert in_time.status == "disputed"


def test_not_participant(db, settings, people):
    ann, bob, cy, _ = people
    match = _record(db, settings, ann, bob)
    with pytest.raises(MatchError):
        svc.dispute(db, settings, match, cy, "not mine")
    with pytest.raises(MatchError):
        svc.withdraw(db, settings, match, cy)
    assert match.status == "active"
    assert not svc.can_dispute(match, cy, utcnow()) and not svc.can_withdraw(match, cy, utcnow())


def test_dispute_refused_cases(db, settings, people):
    ann, bob, *_ = people
    match = _record(db, settings, ann, bob)
    with pytest.raises(MatchError):
        svc.dispute(db, settings, match, ann, "my own match")
    for reason in ("", "   ", "x" * 501):
        with pytest.raises(MatchError):
            svc.dispute(db, settings, match, bob, reason)
    svc.dispute(db, settings, match, bob, "x" * 500)
    with pytest.raises(MatchError, match="counts"):
        svc.dispute(db, settings, match, bob, "again")


def test_can_helpers(db, settings, people):
    ann, bob, *_ = people
    match = _record(db, settings, ann, bob)
    now = utcnow()
    assert svc.can_withdraw(match, ann, now) and not svc.can_withdraw(match, bob, now)
    assert svc.can_dispute(match, bob, now) and not svc.can_dispute(match, ann, now)
    later = match.created_at + timedelta(hours=48, seconds=1)
    assert not svc.can_withdraw(match, ann, later) and not svc.can_dispute(match, bob, later)
    svc.dispute(db, settings, match, bob, "no")
    assert svc.can_withdraw(match, ann, now) and not svc.can_dispute(match, bob, now)


def test_admin_set_status(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    rating = ann.rating
    svc.dispute(db, settings, match, bob, "no")
    svc.admin_set_status(db, settings, match, root, "active")
    assert match.status == "active" and match.status_changed_by_id == root.id and ann.rating == rating
    svc.admin_set_status(db, settings, match, root, "void")
    assert match.status == "void" and ann.rating == 1000.0
    assert db.scalar(select(func.count()).select_from(PlayerAward)) == 0


def test_admin_set_status_refused_cases(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    with pytest.raises(MatchError, match="admins"):
        svc.admin_set_status(db, settings, match, ann, "void")
    with pytest.raises(MatchError):
        svc.admin_set_status(db, settings, match, root, "disputed")
    with pytest.raises(MatchError, match="disputed"):
        svc.admin_set_status(db, settings, match, root, "active")
    svc.admin_set_status(db, settings, match, root, "void")
    with pytest.raises(MatchError, match="already"):
        svc.admin_set_status(db, settings, match, root, "void")
    with pytest.raises(MatchError, match="disputed"):
        svc.admin_set_status(db, settings, match, root, "active")


def test_admin_void_works_after_the_window(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    _age(db, match, timedelta(days=30))
    svc.admin_set_status(db, settings, match, root, "void")
    assert match.status == "void"


def test_admin_correct_changes_scores_and_date(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob, games=WIN_2_1)
    old = _local(settings, -timedelta(days=30))
    svc.admin_correct(db, settings, match, root, 5, quick=(0, 3), played_local=old)
    assert (match.best_of, match.reporter_games, match.opponent_games, match.detailed) == (5, 0, 3, False)
    assert utcnow() - match.played_at > timedelta(days=29)
    assert db.scalar(select(func.count()).select_from(Game)) == 0
    assert bob.rating > 1000 > ann.rating
    assert match.status == "active"


def test_admin_correct_replaces_games_with_same_numbers(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob, games=WIN_2_1)
    played_at = match.played_at
    svc.admin_correct(db, settings, match, root, 3, games=[(5, 11), (11, 8), (3, 11)])
    assert [(g.number, g.reporter_points) for g in match.games] == [(1, 5), (2, 11), (3, 3)]
    assert (match.reporter_games, match.opponent_games, match.played_at) == (1, 2, played_at)


def test_admin_correct_refused_cases(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    with pytest.raises(MatchError, match="admins"):
        svc.admin_correct(db, settings, match, ann, 3, quick=(2, 1))
    with pytest.raises(MatchError):
        svc.admin_correct(db, settings, match, root, 3, quick=(2, 2))
    with pytest.raises(MatchError, match="future"):
        svc.admin_correct(
            db, settings, match, root, 3, quick=(2, 1), played_local=_local(settings, timedelta(hours=1))
        )
    assert (match.reporter_games, match.opponent_games) == (2, 0)


def test_failed_write_rolls_back(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    with pytest.raises(MatchError):
        svc.admin_correct(db, settings, match, root, 3, quick=(2, 2))
    db.refresh(match)
    assert (match.reporter_games, match.opponent_games) == (2, 0)


def test_write_after_a_read_in_the_same_session(db, settings, people):
    ann, bob, *_ = people
    db.scalar(select(func.count()).select_from(Match))  # begins a transaction, like a router's lookups do
    assert db.in_transaction()
    _record(db, settings, ann, bob)


def test_preview_matches_the_saved_result(db, settings, people):
    ann, bob, *_ = people
    before = (ann.rating, bob.rating, db.scalar(select(func.count()).select_from(Match)))
    p = svc.preview(db, ann, bob, 3, 2, 0)
    assert (ann.rating, bob.rating, db.scalar(select(func.count()).select_from(Match))) == before
    assert not db.new and not db.dirty

    _record(db, settings, ann, bob)
    assert p.reporter.before == 1000.0 and p.reporter.after == pytest.approx(ann.rating)
    assert p.opponent.after == pytest.approx(bob.rating)
    assert p.reporter.delta > 0 > p.opponent.delta


def test_preview_tiers(db, settings, people):
    ann, bob, *_ = people
    ann.rating = 949.0
    bob.rating = 1050.5
    p = svc.preview(db, ann, bob, 1, 1, 0)
    assert (p.reporter.tier_before.name, p.reporter.tier_after.name) == ("Master Student", "PhD Student")
    assert (p.opponent.tier_before.name, p.opponent.tier_after.name) == ("Postdoc", "PhD Student")


def test_preview_when_the_opponent_wins(db, settings, people):
    ann, bob, *_ = people
    p = svc.preview(db, ann, bob, 5, 1, 3)
    assert p.opponent.delta > 0 > p.reporter.delta


def test_preview_refuses_bad_input(db, settings, people):
    ann, bob, *_ = people
    with pytest.raises(MatchError):
        svc.preview(db, ann, bob, 3, 1, 1)
    with pytest.raises(MatchError, match="yourself"):
        svc.preview(db, ann, ann, 3, 2, 0)


def test_admin_decision_is_final(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    svc.dispute(db, settings, match, bob, "no")
    assert not svc.decided_by_admin(match) and svc.can_withdraw(match, ann, utcnow())
    svc.admin_set_status(db, settings, match, root, "active")
    assert svc.decided_by_admin(match)
    assert not svc.can_dispute(match, bob, utcnow()) and not svc.can_withdraw(match, ann, utcnow())
    with pytest.raises(MatchError, match="admin has decided"):
        svc.dispute(db, settings, match, bob, "still no")
    with pytest.raises(MatchError, match="admin has decided"):
        svc.withdraw(db, settings, match, ann)
    assert match.status == "active"


def test_admin_correction_is_final(db, settings, people):
    ann, bob, cy, root = people
    active = _record(db, settings, ann, bob)
    svc.admin_correct(db, settings, active, root, 3, quick=(2, 1))
    assert (active.status, active.status_changed_by_id) == ("active", root.id)
    with pytest.raises(MatchError, match="admin has decided"):
        svc.dispute(db, settings, active, bob, "no")
    with pytest.raises(MatchError, match="admin has decided"):
        svc.withdraw(db, settings, active, ann)

    disputed = _record(db, settings, ann, bob)
    svc.dispute(db, settings, disputed, bob, "no")
    svc.admin_correct(db, settings, disputed, root, 3, quick=(1, 2))
    assert disputed.status == "disputed" and svc.decided_by_admin(disputed)
    with pytest.raises(MatchError, match="admin has decided"):
        svc.withdraw(db, settings, disputed, ann)


def test_player_actions_not_admin_decided(db, settings, people):
    ann, bob, *_ = people
    withdrawn = _record(db, settings, ann, bob)
    svc.withdraw(db, settings, withdrawn, ann)
    disputed = _record(db, settings, ann, bob)
    svc.dispute(db, settings, disputed, bob, "no")
    assert not svc.decided_by_admin(withdrawn) and not svc.decided_by_admin(disputed)
    assert not svc.decided_by_admin(_record(db, settings, ann, bob))


def test_decided_by_admin_reads_the_stored_flag(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    match.status, match.status_changed_at, match.status_changed_by_id = "void", utcnow(), ann.id
    assert not svc.decided_by_admin(match)  # looks like a withdrawal
    match.admin_decided = True  # ...until the flag says an admin did it
    assert svc.decided_by_admin(match) and not svc.can_withdraw(match, ann, utcnow())


def test_mark_seen_only_for_the_opponent_and_once(db, settings, people):
    ann, bob, cy, root = people
    match = _record(db, settings, ann, bob)
    assert not svc.mark_seen(db, match, ann) and not svc.mark_seen(db, match, cy)
    assert not svc.mark_seen(db, match, root) and match.opponent_seen_at is None
    assert svc.mark_seen(db, match, bob)
    seen = match.opponent_seen_at
    assert seen is not None and not svc.mark_seen(db, match, bob) and match.opponent_seen_at == seen


def test_games_won():
    assert svc.games_won(3, WIN_2_1) == (2, 1)
    with pytest.raises(MatchError, match="after"):
        svc.games_won(3, [(11, 5), (11, 7), (11, 3)])
