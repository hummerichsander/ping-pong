"""The "Up for a game?" board: posts, "I'm in" responses, expiry and cleanup. See docs/spec.md, Up for a game?

Every read filters `ends_at > now`, so nothing depends on when ended posts are deleted; `purge_expired`
deletes them.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app.config import Settings
from app.db import write
from app.domain import board as rules
from app.domain.board import BoardError
from app.models import GamePost, GameResponse, Player
from app.timeutil import from_local, to_local, utcnow

__all__ = [
    "BoardError",
    "PostView",
    "delete_post",
    "join",
    "leave",
    "mark_seen",
    "open_posts",
    "own_post",
    "purge_expired",
    "save_post",
]


@dataclass(frozen=True)
class PostView:
    """A post ready to show: `when` is the text of its window, `responders` are the live players who are in,
    earliest first, `mine` says the viewer made it and `joined` that the viewer is in."""

    post: GamePost
    player: Player
    when: str
    responders: list[Player]
    mine: bool
    joined: bool


def _delete_ended(db: Session, now: datetime) -> int:
    """Delete the posts that ended at or before `now`, with their responses. The caller holds `write(db)`."""
    ended = select(GamePost.id).where(GamePost.ends_at <= now)
    db.execute(
        delete(GameResponse).where(GameResponse.post_id.in_(ended)),
        execution_options={"synchronize_session": False},
    )
    return db.execute(delete(GamePost).where(GamePost.ends_at <= now)).rowcount


def purge_expired(db: Session, now: datetime | None = None) -> int:
    """Delete ended posts (responses with them) and return how many went. A read first; the write happens
    only when something ended."""
    now = now or utcnow()
    if not db.scalar(select(exists().where(GamePost.ends_at <= now))):
        return 0
    with write(db):
        return _delete_ended(db, now)


def save_post(
    db: Session,
    settings: Settings,
    player: Player,
    when: str,
    start: str | None,
    until: str | None,
    note: str | None,
    now: datetime | None = None,
) -> GamePost:
    """Create `player`'s post or change it (its responses stay). `when` is `"now"` or `"later"`, `start` and
    `until` are local `HH:MM` texts. Raises `BoardError` (with the field) when the form is refused; nothing
    changes then."""
    now = now or utcnow()
    clean_note = rules.clean_line(note, rules.NOTE_MAX, "note")
    starts, ends = rules.window(to_local(now, settings), when, start, until)
    starts_utc = from_local(starts, settings) if starts else None
    ends_utc = from_local(ends, settings)
    with write(db):
        _delete_ended(db, now)
        post = db.scalar(select(GamePost).where(GamePost.player_id == player.id))
        if post is None:
            post = GamePost(player_id=player.id, created_at=now)
            db.add(post)
        post.starts_at = starts_utc
        post.ends_at = ends_utc
        post.note = clean_note
        post.updated_at = now
    return post


def delete_post(db: Session, player: Player, now: datetime | None = None) -> None:
    """Take `player`'s post down, with its responses. Nothing to take down is fine."""
    with write(db):
        post_id = select(GamePost.id).where(GamePost.player_id == player.id)
        db.execute(
            delete(GameResponse).where(GameResponse.post_id.in_(post_id)),
            execution_options={"synchronize_session": False},
        )
        db.execute(delete(GamePost).where(GamePost.player_id == player.id))


def join(db: Session, player: Player, post_id: int, now: datetime | None = None) -> None:
    """Say "I'm in" on a post. Twice is one response. Raises `BoardError` ("That game is off." on `gone`) when
    the post has ended or was taken down, or when it is `player`'s own."""
    now = now or utcnow()
    purge_expired(db, now)
    off = BoardError("That game is off.", "gone")
    with write(db):
        post = db.scalar(
            select(GamePost).where(GamePost.id == post_id).execution_options(populate_existing=True)
        )
        if post is None or post.ends_at <= now:
            raise off
        if post.player_id == player.id:
            raise BoardError("You can't join your own game.")
        if db.scalar(
            select(GameResponse.id).where(
                GameResponse.post_id == post.id, GameResponse.player_id == player.id
            )
        ):
            return
        db.add(GameResponse(post_id=post.id, player_id=player.id, created_at=now))


def leave(db: Session, player: Player, post_id: int) -> None:
    """Take "I'm in" back. Never raises: what isn't there stays absent."""
    with write(db):
        db.execute(
            delete(GameResponse).where(GameResponse.post_id == post_id, GameResponse.player_id == player.id)
        )


def own_post(db: Session, player: Player, now: datetime | None = None) -> GamePost | None:
    """`player`'s open post, or None."""
    now = now or utcnow()
    return db.scalar(select(GamePost).where(GamePost.player_id == player.id, GamePost.ends_at > now))


def open_posts(
    db: Session, settings: Settings, viewer: Player, now: datetime | None = None, limit: int | None = None
) -> list[PostView]:
    """The posts that haven't ended, of players who are still there: the viewer's own first, then by start
    ("Now" posts by when they were posted), earliest first."""
    now = now or utcnow()
    query = (
        select(GamePost)
        .join(Player, Player.id == GamePost.player_id)
        .where(GamePost.ends_at > now, Player.deleted_at.is_(None))
        .options(
            joinedload(GamePost.player), selectinload(GamePost.responses).joinedload(GameResponse.player)
        )
        .order_by(
            GamePost.player_id != viewer.id,
            func.coalesce(GamePost.starts_at, GamePost.created_at),
            GamePost.id,
        )
        .limit(limit)
        .execution_options(populate_existing=True)
    )
    local_now = to_local(now, settings)
    views = []
    for post in db.scalars(query).unique():
        responders = [r.player for r in post.responses if r.player.deleted_at is None]
        starts = to_local(post.starts_at, settings) if post.starts_at else None
        views.append(
            PostView(
                post=post,
                player=post.player,
                when=rules.when_text(starts, to_local(post.ends_at, settings), local_now),
                responders=responders,
                mine=post.player_id == viewer.id,
                joined=any(p.id == viewer.id for p in responders),
            )
        )
    return views


def mark_seen(db: Session, player: Player, now: datetime | None = None) -> bool:
    """Mark the responses on `player`'s open post as seen. Writes only when something is unseen; says whether
    it did."""
    now = now or utcnow()
    post_ids = select(GamePost.id).where(GamePost.player_id == player.id, GamePost.ends_at > now)
    unseen = GameResponse.post_id.in_(post_ids), GameResponse.seen_at.is_(None)
    if not db.scalar(select(exists().where(*unseen))):
        return False
    with write(db):
        db.execute(update(GameResponse).where(*unseen).values(seen_at=now))
    return True
