"""ORM models. Matches and games are the only entered facts; the rest is rewritten by the ledger rebuild."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.timeutil import utcnow

__all__ = [
    "Base",
    "Game",
    "GamePost",
    "GameResponse",
    "Match",
    "Player",
    "PlayerAward",
    "RatingChange",
    "Token",
]


class Player(Base):
    """A person on the ladder. The rating and counters are derived and only written by the ledger rebuild."""

    __tablename__ = "players"

    id: Mapped[int] = mapped_column(primary_key=True)
    display_name: Mapped[str] = mapped_column(String(24))
    name_key: Mapped[str] = mapped_column(String(24), unique=True)
    avatar_color: Mapped[str] = mapped_column(String(10))
    avatar_face: Mapped[str] = mapped_column(String(10))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"))
    contact: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)

    rating: Mapped[float] = mapped_column(Float, default=1000.0)
    matches_played: Mapped[int] = mapped_column(Integer, default=0)
    wins: Mapped[int] = mapped_column(Integer, default=0)
    losses: Mapped[int] = mapped_column(Integer, default=0)
    streak: Mapped[int] = mapped_column(Integer, default=0)
    best_streak: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def is_deleted(self) -> bool:
        """Whether the account was deleted (anonymised)."""
        return self.deleted_at is not None


class Token(Base):
    """A poster, invite or reset link. Only the SHA-256 is stored, plus the poster's readable token."""

    __tablename__ = "tokens"
    # AUTOINCREMENT, so a renewed poster never gets the id of the one it replaces: the session keeps that id.
    __table_args__ = (
        CheckConstraint("kind IN ('poster', 'invite', 'reset')", name="ck_tokens_kind"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    plain: Mapped[str | None] = mapped_column(String(64))
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)


class Match(Base):
    """A singles match entered by the reporter against the opponent."""

    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint("reporter_id != opponent_id", name="ck_matches_different_players"),
        CheckConstraint("best_of IN (1, 3, 5)", name="ck_matches_best_of"),
        CheckConstraint("status IN ('active', 'disputed', 'void')", name="ck_matches_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    opponent_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    best_of: Mapped[int] = mapped_column(Integer)
    reporter_games: Mapped[int] = mapped_column(Integer)
    opponent_games: Mapped[int] = mapped_column(Integer)
    detailed: Mapped[bool] = mapped_column(Boolean, default=False)
    played_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(10), default="active", index=True)
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime)
    dispute_reason: Mapped[str | None] = mapped_column(Text)
    status_changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"))
    admin_decided: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    opponent_seen_at: Mapped[datetime | None] = mapped_column(DateTime)

    reporter: Mapped[Player] = relationship(foreign_keys=[reporter_id])
    opponent: Mapped[Player] = relationship(foreign_keys=[opponent_id])
    games: Mapped[list["Game"]] = relationship(
        order_by="Game.number", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def winner_id(self) -> int:
        """Id of the player with more games."""
        return self.reporter_id if self.reporter_games > self.opponent_games else self.opponent_id

    @property
    def loser_id(self) -> int:
        """Id of the player with fewer games."""
        return self.opponent_id if self.reporter_games > self.opponent_games else self.reporter_id

    def games_for(self, player_id: int) -> tuple[int, int]:
        """Games won and lost by the given player (who must be reporter or opponent)."""
        if player_id == self.reporter_id:
            return self.reporter_games, self.opponent_games
        if player_id == self.opponent_id:
            return self.opponent_games, self.reporter_games
        raise ValueError(f"player {player_id} did not play match {self.id}")


class Game(Base):
    """One game of a detailed match."""

    __tablename__ = "games"
    __table_args__ = (UniqueConstraint("match_id", "number", name="uq_games_match_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    reporter_points: Mapped[int] = mapped_column(Integer)
    opponent_points: Mapped[int] = mapped_column(Integer)


class RatingChange(Base):
    """One player's rating movement in one match (derived, rewritten by the ledger rebuild)."""

    __tablename__ = "rating_changes"
    __table_args__ = (
        UniqueConstraint("match_id", "player_id", name="uq_rating_changes_match_player"),
        Index("ix_rating_changes_player_played_at", "player_id", "played_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"))
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    rating_before: Mapped[float] = mapped_column(Float)
    rating_after: Mapped[float] = mapped_column(Float)
    k: Mapped[int] = mapped_column(Integer)
    won: Mapped[bool] = mapped_column(Boolean)
    played_at: Mapped[datetime] = mapped_column(DateTime)


class PlayerAward(Base):
    """An award a player earned, once per code (derived, rewritten by the ledger rebuild)."""

    __tablename__ = "player_awards"
    __table_args__ = (UniqueConstraint("player_id", "code", name="uq_player_awards_player_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    code: Mapped[str] = mapped_column(String(40))
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"))
    earned_at: Mapped[datetime] = mapped_column(DateTime)


class GamePost(Base):
    """A player's open "Up for a game?" post, one per player. `starts_at` is None for "Now"; `ends_at` is the
    window's end or the next local midnight. Ended posts are never read and are deleted by
    `services.board.purge_expired`."""

    __tablename__ = "game_posts"
    __table_args__ = (UniqueConstraint("player_id", name="uq_game_posts_player"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    starts_at: Mapped[datetime | None] = mapped_column(DateTime)
    ends_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    note: Mapped[str | None] = mapped_column(String(140))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    player: Mapped[Player] = relationship()
    responses: Mapped[list["GameResponse"]] = relationship(
        order_by="[GameResponse.created_at, GameResponse.id]",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class GameResponse(Base):
    """One player's "I'm in" on a post; `seen_at` is when the poster opened the board after it."""

    __tablename__ = "game_responses"
    __table_args__ = (UniqueConstraint("post_id", "player_id", name="uq_game_responses_post_player"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("game_posts.id", ondelete="CASCADE"))
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime)

    player: Mapped[Player] = relationship()
