"""Model constraints, helpers and cascades."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import Game, Match, Player, PlayerAward, RatingChange, Token
from app.timeutil import utcnow
from tests.factories import make_match, make_player


def test_player_defaults(db):
    p = make_player(db, "Ada")
    db.commit()
    assert (p.rating, p.matches_played, p.wins, p.losses, p.streak, p.best_streak) == (1000.0, 0, 0, 0, 0, 0)
    assert not p.is_deleted
    p.deleted_at = utcnow()
    assert p.is_deleted


def test_name_key_unique(db):
    make_player(db, "Ada")
    with pytest.raises(IntegrityError):
        make_player(db, "ada")


def test_player_defaults_have_no_password_and_no_admin_rights(db):
    p = make_player(db, "Ada")
    assert p.password_hash is None and p.is_admin is False and p.invited_by_id is None


def test_token_kind_checked(db):
    db.add(Token(kind="magic", token_hash="x" * 64))
    with pytest.raises(IntegrityError):
        db.flush()


def test_two_anonymised_players(db):
    a = make_player(db, "Ada")
    b = make_player(db, "Bob")
    a.name_key, b.name_key = "former player 1", "former player 2"
    db.flush()


def test_self_match_rejected(db):
    a = make_player(db, "Ada")
    with pytest.raises(IntegrityError):
        make_match(db, a, a)


@pytest.mark.parametrize("best_of", [0, 2, 4, 7])
def test_best_of_rejected(db, best_of):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    with pytest.raises(IntegrityError):
        make_match(db, a, b, best_of=best_of)


def test_unknown_status_rejected(db):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    with pytest.raises(IntegrityError):
        make_match(db, a, b, status="pending")


@pytest.mark.parametrize("status", ["active", "disputed", "void"])
def test_known_status_accepted(db, status):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    assert make_match(db, a, b, status=status).status == status


def test_match_helpers(db):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    m = make_match(db, a, b, quick=(1, 2))
    assert (m.winner_id, m.loser_id) == (b.id, a.id)
    assert m.games_for(a.id) == (1, 2)
    assert m.games_for(b.id) == (2, 1)
    assert not m.detailed
    with pytest.raises(ValueError):
        m.games_for(999)


def test_detailed_match_games_ordered(db):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    m = make_match(db, a, b, games=[(11, 5), (9, 11), (11, 7)])
    db.commit()
    db.expire_all()
    m = db.get(Match, m.id)
    assert m.detailed
    assert (m.reporter_games, m.opponent_games) == (2, 1)
    assert [g.number for g in m.games] == [1, 2, 3]
    assert m.games[1].opponent_points == 11


def test_game_number_unique(db):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    m = make_match(db, a, b, games=[(11, 5), (11, 5)])
    db.add(Game(match_id=m.id, number=1, reporter_points=11, opponent_points=0))
    with pytest.raises(IntegrityError):
        db.flush()


def test_match_delete_cascades(db):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    m = make_match(db, a, b, games=[(11, 5), (11, 5)])
    now = utcnow()
    db.add(
        RatingChange(
            match_id=m.id,
            player_id=a.id,
            rating_before=1000,
            rating_after=1020,
            k=40,
            won=True,
            played_at=now,
        )
    )
    db.add(PlayerAward(player_id=a.id, code="noether", match_id=m.id, earned_at=now))
    db.commit()
    db.delete(m)
    db.commit()
    for model in (Match, Game, RatingChange, PlayerAward):
        assert db.scalars(select(model)).all() == []
    assert len(db.scalars(select(Player)).all()) == 2


def test_rating_change_and_award_unique(db):
    a, b = make_player(db, "Ada"), make_player(db, "Bob")
    m = make_match(db, a, b)
    now = utcnow()
    db.add(PlayerAward(player_id=a.id, code="x", match_id=m.id, earned_at=now))
    db.flush()
    db.add(PlayerAward(player_id=a.id, code="x", match_id=m.id, earned_at=now))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    a, b = make_player(db, "Cy"), make_player(db, "Di")
    m = make_match(db, a, b)
    args = dict(
        match_id=m.id, player_id=a.id, rating_before=1000, rating_after=1010, k=40, won=True, played_at=now
    )
    db.add(RatingChange(**args))
    db.flush()
    db.add(RatingChange(**args))
    with pytest.raises(IntegrityError):
        db.flush()
