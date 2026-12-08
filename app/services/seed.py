"""Deterministic demo data for development: players with hidden strengths and a season of matches."""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import WRITE_LOCK, Base
from app.domain.board import day_end
from app.models import Game, GamePost, GameResponse, Match, Player
from app.services import ledger
from app.services.auth import AVATAR_COLORS, AVATAR_FACES
from app.timeutil import from_local, to_local, utcnow

NAMES = (
    "Mateo R.",
    "Lena K.",
    "Jonas B.",
    "Priya S.",
    "Hannah W.",
    "Tomas G.",
    "Yuki T.",
    "Elif D.",
    "Noah F.",
    "Sofia M.",
    "Anton L.",
    "Mei C.",
    "Felix H.",
    "Amara O.",
    "Lukas P.",
    "Ines V.",
    "Omar A.",
    "Clara N.",
    "Ravi J.",
    "Greta E.",
    "Daniel Z.",
    "Nora I.",
    "Kenji U.",
    "Marta Q.",
)
QUICK_SHARE = 0.3
DISPUTED = 2
VOIDED = 1


class SeedError(ValueError):
    """The demo data can't be created with the given options."""


@dataclass(frozen=True)
class SeedResult:
    """What `seed` created."""

    players: int
    matches: int


def reset_tables(engine: Engine) -> None:
    """Drop and recreate every table from the models."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


CONTACTS = ("Room 4.12", "@ada on Mattermost", "Office 2.07, mornings")


def _seed_board(db: Session, settings: Settings, people: list[Player], now: datetime) -> None:
    """Two "Now" posts from the first two players, the third player in on the first, and a "how to reach me"
    line for the first three. No `rng`, so the matches stay as they were."""
    for person, line in zip(people[:3], CONTACTS, strict=False):
        person.contact = line
    ends = from_local(day_end(to_local(now, settings)), settings)
    posts = [
        GamePost(
            player_id=people[0].id, ends_at=ends, note="Best of 5, any level.", created_at=now, updated_at=now
        ),
        GamePost(
            player_id=people[1].id, ends_at=ends, note="Warm-up rally first.", created_at=now, updated_at=now
        ),
    ]
    db.add_all(posts)
    db.flush()
    db.add(GameResponse(post_id=posts[0].id, player_id=people[2].id, created_at=now))


def seed(
    db: Session,
    settings: Settings,
    *,
    players: int = 14,
    matches: int = 300,
    seed: int = 7,
    days: int = 120,
    now: datetime | None = None,
) -> SeedResult:
    """Create `players` players and `matches` matches spread over the last `days` days, then rebuild.

    The same arguments (and `now`) give the same data. Each player gets a hidden strength that drives who wins
    and by how much. 30 % of the matches are quick entries, 2 are disputed and 1 is void. Refuses when
    players already exist, because the names would collide.
    """
    if not 2 <= players <= len(NAMES):
        raise SeedError(f"--players must be between 2 and {len(NAMES)}")
    if matches < 0:
        raise SeedError("--matches can't be negative")
    now = now or utcnow()
    rng = random.Random(seed)

    with WRITE_LOCK, db.begin():
        if db.scalar(select(func.count()).select_from(Player)):
            raise SeedError("The database already has players; use --reset to start over")
        strength: dict[int, float] = {}
        people: list[Player] = []
        for name in rng.sample(NAMES, players):
            person = Player(
                display_name=name,
                name_key=name.lower(),
                avatar_color=rng.choice(AVATAR_COLORS),
                avatar_face=rng.choice(AVATAR_FACES),
                created_at=now - timedelta(days=days + 1),
            )
            db.add(person)
            people.append(person)
        db.flush()
        for person in people:
            strength[person.id] = rng.gauss(1000, 130)

        rows = [_make_match(rng, settings, people, strength, now, days) for _ in range(matches)]
        rows.sort(key=lambda m: m.played_at)
        for n, i in enumerate(rng.sample(range(matches), min(matches, DISPUTED + VOIDED))):
            m = rows[i]
            if n < DISPUTED:
                m.status = "disputed"
                m.dispute_reason = "I remember that score differently."
                m.status_changed_by_id = m.opponent_id
            else:
                m.status = "void"
                m.status_changed_by_id = m.reporter_id
            m.status_changed_at = min(m.created_at + timedelta(hours=3), now)
        db.add_all(rows)
        db.flush()
        ledger.rebuild(db, settings)
        _seed_board(db, settings, people, now)
    return SeedResult(players=players, matches=matches)


def _make_match(
    rng: random.Random,
    settings: Settings,
    people: list[Player],
    strength: dict[int, float],
    now: datetime,
    days: int,
) -> Match:
    """One random match; stronger players win more games, and win them by more."""
    a, b = rng.sample(people, 2)
    best_of = rng.choices((1, 3, 5), weights=(3, 5, 2))[0]
    need = (best_of + 1) // 2
    p_game = 1 / (1 + 10 ** ((strength[b.id] - strength[a.id]) / 300))

    played_at = _random_time(rng, settings, now, days)
    games_a = games_b = 0
    points: list[tuple[int, int]] = []
    while need not in (games_a, games_b):
        a_wins = rng.random() < p_game
        games_a += a_wins
        games_b += not a_wins
        points.append(_game_points(rng, a_wins, abs(p_game - 0.5)))

    quick = rng.random() < QUICK_SHARE
    match = Match(
        reporter_id=a.id,
        opponent_id=b.id,
        best_of=best_of,
        reporter_games=games_a,
        opponent_games=games_b,
        detailed=not quick,
        played_at=played_at,
        created_at=min(played_at + timedelta(minutes=rng.randint(1, 20)), now),
        status="active",
    )
    if not quick:
        match.games = [
            Game(number=i, reporter_points=x, opponent_points=y) for i, (x, y) in enumerate(points, 1)
        ]
    return match


def _random_time(rng: random.Random, settings: Settings, now: datetime, days: int) -> datetime:
    """A time in the last `days` days, mostly between lunch and evening in local time."""
    local_now = to_local(now, settings)
    day = (local_now - timedelta(days=rng.randint(0, days - 1))).replace(tzinfo=None)
    hour = rng.choices(
        (9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 23),
        weights=(1, 1, 2, 5, 5, 3, 3, 3, 2, 2, 1, 1, 1, 1),
    )[0]
    local = day.replace(hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59), microsecond=0)
    return min(from_local(local, settings), now - timedelta(minutes=1))


def _game_points(rng: random.Random, a_wins: bool, edge: float) -> tuple[int, int]:
    """A valid game score; close matchups (small `edge`) produce more tight games and deuces."""
    if rng.random() < 0.15:
        low = rng.randint(10, 14)
        high = low + 2
    else:
        low = max(0, min(9, round(rng.gauss(7 - 6 * edge, 2.2))))
        high = 11
    return (high, low) if a_wins else (low, high)
