"""Test factories. Both only flush; the caller commits."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Game, Match, Player
from app.timeutil import utcnow


def make_player(
    db: Session, name: str, email: str | None = None, color: str = "orange", face: str = "happy"
) -> Player:
    """Create a player; the email defaults to `<name>@uni-heidelberg.de` lower-cased with spaces removed."""
    if email is None:
        email = f"{name.lower().replace(' ', '.')}@uni-heidelberg.de"
    player = Player(
        email=email, display_name=name, name_key=name.lower(), avatar_color=color, avatar_face=face
    )
    db.add(player)
    db.flush()
    return player


def make_match(
    db: Session,
    a: Player,
    b: Player,
    games: list[tuple[int, int]] | None = None,
    quick: tuple[int, int] | None = None,
    best_of: int = 3,
    played_at: datetime | None = None,
    status: str = "active",
) -> Match:
    """Create a match of reporter `a` against opponent `b`.

    Give `games` as per-game points `[(11, 5), ...]` (a detailed match, games won are counted from them), or
    `quick=(2, 0)` as games won only. With neither, `a` wins `quick=(2, 0)`.
    """
    if games is not None and quick is not None:
        raise ValueError("give games or quick, not both")
    if games is None and quick is None:
        quick = (2, 0)
    if games is not None:
        reporter_games = sum(1 for x, y in games if x > y)
        opponent_games = len(games) - reporter_games
    else:
        reporter_games, opponent_games = quick
    match = Match(
        reporter_id=a.id,
        opponent_id=b.id,
        best_of=best_of,
        reporter_games=reporter_games,
        opponent_games=opponent_games,
        detailed=games is not None,
        played_at=played_at or utcnow() - timedelta(minutes=1),
        status=status,
    )
    if games is not None:
        match.games = [
            Game(number=i, reporter_points=x, opponent_points=y) for i, (x, y) in enumerate(games, start=1)
        ]
    db.add(match)
    db.flush()
    return match
