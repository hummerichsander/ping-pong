"""Awards and the replay tracker that earns them. See docs/spec.md, section Awards.

Pure logic: the tracker is fed one `MatchFacts` per player per match, in play order, and says which awards
that player has just earned. Nothing here touches the database.
"""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import pairwise


@dataclass(frozen=True)
class Award:
    """One award as shown on the Awards page and on profiles."""

    code: str
    symbol: str
    name: str
    rarity: str
    description: str


AWARDS: tuple[Award, ...] = (
    Award("first_contact", "α", "First Contact", "paper", "Plays their first match."),
    Award("critical_mass", "κ", "Critical Mass", "paper", "Has played 25 matches."),
    Award("avogadro", "Nₐ", "Avogadro", "gold", "Has played 100 matches."),
    Award("five_sigma", "5σ", "Five Sigma", "blue", "Wins 5 matches in a row."),
    Award("perpetual_motion", "∞", "Perpetual Motion", "gold", "Wins 10 matches in a row."),
    Award("gravitational_collapse", "↓", "Gravitational Collapse", "paper", "Loses 5 matches in a row."),
    Award(
        "quantum_tunneling",
        "ℏ",
        "Quantum Tunneling",
        "blue",
        "Beats an opponent rated at least 150 higher before the match.",
    ),
    Award("perfect_vacuum", "∅", "Perfect Vacuum", "gold", "Wins a game 11–0."),
    Award("superposition", "ψ", "Superposition", "paper", "Wins a game with 13 or more points."),
    Award(
        "phase_transition",
        "T꜀",
        "Phase Transition",
        "blue",
        "Wins a best-of-3 or best-of-5 after losing the first game.",
    ),
    Award("maximum_entropy", "S", "Maximum Entropy", "blue", "Has played 8 different opponents."),
    Award("entanglement", "⊗", "Entanglement", "blue", "Has played the same opponent 10 times."),
    Award(
        "noether",
        "∂",
        "Noether's Theorem",
        "gold",
        "Has an exactly even record of at least 5–5 against one opponent.",
    ),
    Award(
        "uncertainty",
        "Δx",
        "Uncertainty Principle",
        "blue",
        "Their last 6 results alternate win and loss.",
    ),
    Award("brownian_motion", "ξ", "Brownian Motion", "blue", "Plays 5 matches on one local day."),
    Award("dark_matter", "☾", "Dark Matter", "paper", "Plays a match at 20:00 or later, local time."),
    Award("cosmic_dawn", "☼", "Cosmic Dawn", "paper", "Plays a match before 09:00, local time."),
    Award("escape_velocity", "vₑ", "Escape Velocity", "blue", "Reaches a rating of 1150."),
)

BY_CODE: dict[str, Award] = {award.code: award for award in AWARDS}

RARITY_ORDER: dict[str, int] = {"gold": 0, "blue": 1, "paper": 2}


@dataclass(frozen=True)
class MatchFacts:
    """One match seen from one player's side.

    `played_local` is an aware datetime already converted to the configured timezone. `games` holds
    (own points, opponent points) per game and is empty for quick entry. `detailed` is False for quick entry.
    """

    player_id: int
    opponent_id: int
    won: bool
    played_local: datetime
    best_of: int
    detailed: bool
    games: tuple[tuple[int, int], ...]
    rating_before: float
    opponent_rating_before: float
    rating_after: float


@dataclass
class PlayerHistory:
    """Everything the rules need to know about one player's matches so far, this one included."""

    results: list[bool] = field(default_factory=list)
    opponents: Counter[int] = field(default_factory=Counter)
    wins_against: Counter[int] = field(default_factory=Counter)
    losses_against: Counter[int] = field(default_factory=Counter)
    per_day: Counter[date] = field(default_factory=Counter)
    earned: set[str] = field(default_factory=set)


Rule = Callable[[PlayerHistory, MatchFacts], bool]


def _trailing(results: list[bool], value: bool) -> int:
    """Length of the run of `value` at the end of `results`."""
    count = 0
    for result in reversed(results):
        if result is not value:
            break
        count += 1
    return count


def _alternating(results: list[bool], length: int) -> bool:
    """Whether the last `length` results exist and each differs from the one before."""
    if len(results) < length:
        return False
    tail = results[-length:]
    return all(a != b for a, b in pairwise(tail))


def _won_games(f: MatchFacts) -> list[tuple[int, int]]:
    """Games the player won; quick-entry matches have none."""
    if not f.detailed:
        return []
    return [(own, opp) for own, opp in f.games if own > opp]


def _noether(h: PlayerHistory, f: MatchFacts) -> bool:
    wins = h.wins_against[f.opponent_id]
    return wins == h.losses_against[f.opponent_id] and wins >= 5


def _phase_transition(h: PlayerHistory, f: MatchFacts) -> bool:
    if not (f.detailed and f.won and f.best_of in (3, 5) and f.games):
        return False
    own, opp = f.games[0]
    return own < opp


RULES: dict[str, Rule] = {
    "first_contact": lambda h, f: len(h.results) >= 1,
    "critical_mass": lambda h, f: len(h.results) >= 25,
    "avogadro": lambda h, f: len(h.results) >= 100,
    "five_sigma": lambda h, f: _trailing(h.results, True) >= 5,
    "perpetual_motion": lambda h, f: _trailing(h.results, True) >= 10,
    "gravitational_collapse": lambda h, f: _trailing(h.results, False) >= 5,
    "quantum_tunneling": lambda h, f: f.won and f.opponent_rating_before - f.rating_before >= 150,
    "perfect_vacuum": lambda h, f: (11, 0) in _won_games(f),
    "superposition": lambda h, f: any(own >= 13 for own, _ in _won_games(f)),
    "phase_transition": _phase_transition,
    "maximum_entropy": lambda h, f: len(h.opponents) >= 8,
    "entanglement": lambda h, f: h.opponents[f.opponent_id] >= 10,
    "noether": _noether,
    "uncertainty": lambda h, f: _alternating(h.results, 6),
    "brownian_motion": lambda h, f: h.per_day[f.played_local.date()] >= 5,
    "dark_matter": lambda h, f: f.played_local.hour >= 20,
    "cosmic_dawn": lambda h, f: f.played_local.hour < 9,
    "escape_velocity": lambda h, f: f.rating_after >= 1150,
}


class AwardTracker:
    """Replays matches in order and reports each award the first time a player earns it."""

    def __init__(self) -> None:
        self._histories: defaultdict[int, PlayerHistory] = defaultdict(PlayerHistory)

    def observe(self, facts: MatchFacts) -> list[str]:
        """Record one match for `facts.player_id`; return the codes newly earned, in `AWARDS` order."""
        h = self._histories[facts.player_id]
        h.results.append(facts.won)
        h.opponents[facts.opponent_id] += 1
        if facts.won:
            h.wins_against[facts.opponent_id] += 1
        else:
            h.losses_against[facts.opponent_id] += 1
        h.per_day[facts.played_local.date()] += 1

        earned_now = [
            award.code for award in AWARDS if award.code not in h.earned and RULES[award.code](h, facts)
        ]
        h.earned.update(earned_now)
        return earned_now
