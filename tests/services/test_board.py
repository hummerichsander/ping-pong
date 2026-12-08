"""The board's data: posts, responses, expiry, cleanup and the badge."""

from datetime import datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.domain.board import BoardError
from app.models import GamePost, GameResponse, Player
from app.services import admin, board, players, queries
from tests.factories import make_match, make_player

NOON = datetime(2026, 12, 8, 11, 0)  # 12:00 in Berlin
MIDNIGHT = datetime(2026, 12, 8, 23, 0)  # 00:00 on 9 Dec in Berlin


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def post(db, settings, player, when="now", start=None, until=None, note=None, now=NOON):
    return board.save_post(db, settings, player, when, start, until, note, now)


def test_save_post_stores_utc_and_a_clean_note(db, settings):
    ada = make_player(db, "Ada")
    saved = post(db, settings, ada, "later", "16:00", "17:30", "  table\n  two ")
    assert (saved.starts_at, saved.ends_at, saved.note) == (
        datetime(2026, 12, 8, 15, 0),
        datetime(2026, 12, 8, 16, 30),
        "table two",
    )
    now_post = post(db, settings, make_player(db, "Bob"))
    assert (now_post.starts_at, now_post.ends_at, now_post.note) == (None, MIDNIGHT, None)


def test_refused_form_changes_nothing(db, settings):
    ada = make_player(db, "Ada")
    with pytest.raises(BoardError) as error:
        post(db, settings, ada, "later", "16:00", "15:00")
    assert error.value.field == "until"
    with pytest.raises(BoardError) as error:
        post(db, settings, ada, "now", note="x" * 141)
    assert error.value.field == "note"
    assert count(db, GamePost) == 0


def test_one_open_post_per_player(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    first = post(db, settings, ada, note="one")
    board.join(db, bob, first.id, NOON)
    second = post(db, settings, ada, "later", "16:00", note="two")
    assert second.id == first.id and count(db, GamePost) == 1
    assert (second.note, second.created_at) == ("two", NOON)
    assert count(db, GameResponse) == 1  # the response stays through the change
    db.add(GamePost(player_id=ada.id, ends_at=MIDNIGHT))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_save_after_the_old_post_ended_makes_a_new_one(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    old = post(db, settings, ada)
    board.join(db, bob, old.id, NOON)
    later = datetime(2026, 12, 9, 8, 0)
    fresh = post(db, settings, ada, now=later)
    assert fresh.ends_at == datetime(2026, 12, 9, 23, 0)
    assert count(db, GamePost) == 1 and count(db, GameResponse) == 0


def test_delete_post_takes_responses_along(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    board.join(db, bob, post(db, settings, ada).id, NOON)
    board.delete_post(db, ada)
    board.delete_post(db, ada)  # nothing left to take down is fine
    assert count(db, GamePost) == 0 and count(db, GameResponse) == 0


def test_join_is_idempotent(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    p = post(db, settings, ada)
    board.join(db, bob, p.id, NOON)
    board.join(db, bob, p.id, NOON)
    assert count(db, GameResponse) == 1
    board.leave(db, bob, p.id)
    board.leave(db, bob, p.id)
    board.leave(db, bob, 999)
    assert count(db, GameResponse) == 0


def test_cannot_join_own_or_ended_post(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    p = post(db, settings, ada, "later", "10:00", "13:00")
    with pytest.raises(BoardError, match="own game"):
        board.join(db, ada, p.id, NOON)
    with pytest.raises(BoardError, match="That game is off.") as error:
        board.join(db, bob, p.id, datetime(2026, 12, 8, 12, 0))  # 13:00 local: it ended
    assert error.value.field == "gone"
    with pytest.raises(BoardError, match="That game is off."):
        board.join(db, bob, 999, NOON)
    assert count(db, GameResponse) == 0


def test_post_gone_at_local_midnight(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    made = datetime(2026, 12, 8, 22, 30)  # 23:30 local
    p = post(db, settings, ada, now=made)
    board.join(db, bob, p.id, made)
    last_second = datetime(2026, 12, 8, 22, 59, 59)  # 23:59:59 local
    assert [v.post.id for v in board.open_posts(db, settings, bob, last_second)] == [p.id]
    assert board.own_post(db, ada, last_second) is not None
    assert board.open_posts(db, settings, bob, MIDNIGHT) == []
    assert board.own_post(db, ada, MIDNIGHT) is None
    assert count(db, GamePost) == 1  # reads filter; nothing is deleted yet
    assert board.purge_expired(db, MIDNIGHT) == 1
    assert count(db, GamePost) == 0 and count(db, GameResponse) == 0


def test_post_gone_at_window_end(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    post(db, settings, ada, "later", "10:00", "17:30")
    before, at = datetime(2026, 12, 8, 16, 29, 59), datetime(2026, 12, 8, 16, 30)
    assert len(board.open_posts(db, settings, bob, before)) == 1
    assert board.open_posts(db, settings, bob, at) == []
    assert board.purge_expired(db, at) == 1


def test_purge_skips_the_write_when_nothing_expired(db, settings, monkeypatch):
    post(db, settings, make_player(db, "Ada"))

    def refuse(_db):
        raise AssertionError("wrote with nothing to purge")

    monkeypatch.setattr(board, "write", refuse)
    assert board.purge_expired(db, NOON) == 0


def test_open_posts_order_and_views(db, settings):
    ada, bob, cy, di = (make_player(db, n) for n in ("Ada", "Bob", "Cy", "Di"))
    late = post(db, settings, ada, "later", "18:00", "19:00")
    early = post(db, settings, bob, "later", "15:00")
    now_post = post(db, settings, cy, note="free")
    own = post(db, settings, di, "later", "17:00")
    board.join(db, di, early.id, NOON)
    board.join(db, ada, early.id, datetime(2026, 12, 8, 11, 5))
    ghost = make_player(db, "Ghost")
    board.join(db, ghost, early.id, datetime(2026, 12, 8, 11, 6))
    ghost.deleted_at = NOON

    views = board.open_posts(db, settings, di, NOON)
    assert [v.post.id for v in views] == [own.id, now_post.id, early.id, late.id]
    assert [v.when for v in views] == ["From 17:00", "Now", "From 15:00", "18:00–19:00"]
    by_id = {v.post.id: v for v in views}
    assert by_id[early.id].responders == [di, ada]  # earliest first, the deleted one left out
    assert (by_id[early.id].joined, by_id[early.id].mine) == (True, False)
    assert (by_id[own.id].joined, by_id[own.id].mine) == (False, True)
    assert [v.post.id for v in board.open_posts(db, settings, di, NOON, limit=3)] == [
        own.id,
        now_post.id,
        early.id,
    ]


def test_open_posts_leaves_out_deleted_posters(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    post(db, settings, ada)
    ada.deleted_at = NOON
    assert board.open_posts(db, settings, bob, NOON) == []


def test_when_text_follows_the_clock(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    post(db, settings, ada, "later", "10:00", "17:30")
    (view,) = board.open_posts(db, settings, bob, NOON)  # 12:00 local, started at 10:00
    assert view.when == "Now, until 17:30"


def test_badge_counts_new_responses(db, settings):
    ada, bob, cy = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Cy")
    p = post(db, settings, ada)

    def badge(player=ada, now=NOON):
        return queries.badges(db, player, False, now).new_responses

    assert badge() == 0
    board.join(db, bob, p.id, NOON)
    board.join(db, cy, p.id, NOON)
    assert badge() == 2 and badge(bob) == 0
    assert board.mark_seen(db, ada, NOON) is True
    assert badge() == 0
    assert board.mark_seen(db, ada, NOON) is False
    board.leave(db, bob, p.id)
    board.join(db, bob, p.id, NOON)
    assert badge() == 1  # given again counts as new
    assert badge(now=MIDNIGHT) == 0  # an ended post is not counted
    assert board.mark_seen(db, ada, MIDNIGHT) is False


def test_mark_seen_skips_the_write_when_nothing_is_unseen(db, settings, monkeypatch):
    ada = make_player(db, "Ada")
    post(db, settings, ada)

    def refuse(_db):
        raise AssertionError("wrote with nothing unseen")

    monkeypatch.setattr(board, "write", refuse)
    assert board.mark_seen(db, ada, NOON) is False


def test_delete_account_drops_board_rows_and_contact(db, settings):
    ada, bob, cy = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Cy")
    ada.contact = "room 2.14"
    mine, other = post(db, settings, ada), post(db, settings, bob)
    board.join(db, bob, mine.id, NOON)
    board.join(db, ada, other.id, NOON)
    board.join(db, cy, other.id, NOON)
    db.commit()

    players.delete_account(db, settings, ada)

    assert db.get(Player, ada.id).contact is None
    assert db.scalars(select(GamePost.player_id)).all() == [bob.id]
    assert db.scalars(select(GameResponse.player_id)).all() == [cy.id]


def test_merge_drops_removed_players_board_rows(db, settings):
    keep, remove, third = (make_player(db, n) for n in ("Keep", "Remove", "Third"))
    remove.contact = "room 1"
    keep_post, remove_post, third_post = (post(db, settings, p) for p in (keep, remove, third))
    board.join(db, keep, remove_post.id, NOON)
    board.join(db, remove, keep_post.id, NOON)
    board.join(db, remove, third_post.id, NOON)
    board.join(db, third, keep_post.id, NOON)
    make_match(db, remove, third)
    db.commit()

    admin.merge_players(db, settings, keep, remove)

    assert sorted(db.scalars(select(GamePost.player_id))) == sorted([keep.id, third.id])
    rows = db.execute(select(GameResponse.post_id, GameResponse.player_id)).all()
    assert rows == [(keep_post.id, third.id)]
    assert db.get(Player, remove.id).contact is None
