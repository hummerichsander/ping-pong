"""Validation of game and match scores. See docs/spec.md, section Matches."""

from dataclasses import dataclass

FORMATS = (1, 3, 5)
MIN_POINTS = 11
MAX_POINTS = 99


class ScoreError(ValueError):
    """A score that isn't valid; the message is meant for the person who entered it."""


@dataclass(frozen=True)
class GameScore:
    """Points in one game, from the first player's and the second player's side."""

    a: int
    b: int


@dataclass(frozen=True)
class MatchScore:
    """Games won by each side."""

    games_a: int
    games_b: int


def validate_game(g: GameScore) -> None:
    """Raise `ScoreError` unless `g` is a finished game.

    When the loser has 9 points or fewer, the winner has exactly 11; otherwise the winner has exactly the
    loser's points plus 2. Points are 0 to 99.
    """
    hi, lo = max(g.a, g.b), min(g.a, g.b)
    if lo < 0 or hi > MAX_POINTS:
        raise ScoreError(f"{g.a}–{g.b} isn't possible: points are 0 to {MAX_POINTS}")
    if hi == lo:
        raise ScoreError(f"{g.a}–{g.b} is a draw: one side has to win")
    if hi < MIN_POINTS:
        raise ScoreError(f"{g.a}–{g.b} isn't finished: a game goes to {MIN_POINTS}")
    if hi - lo < 2:
        raise ScoreError(f"{g.a}–{g.b} isn't finished: win by 2")
    if lo < MIN_POINTS - 1 and hi != MIN_POINTS:
        raise ScoreError(f"{g.a}–{g.b} can't happen: a game ends as soon as one side reaches {MIN_POINTS}")
    if lo >= MIN_POINTS - 1 and hi - lo != 2:
        raise ScoreError(f"{g.a}–{g.b} can't happen: from 10–10 a game ends with a lead of exactly 2")


def _games(n: int) -> str:
    return f"{n} game" if n == 1 else f"{n} games"


def _games_to_win(best_of: int) -> int:
    if best_of not in FORMATS:
        raise ScoreError(f"Best of {best_of} isn't a format: choose best of 1, 3 or 5")
    return (best_of + 1) // 2


def validate_detailed(best_of: int, games: list[GameScore]) -> MatchScore:
    """Check a match entered game by game and return the games each side won.

    Every game must be valid, the winner must have exactly `(best_of + 1) / 2` games, and no game may be
    played after the match was decided.
    """
    need = _games_to_win(best_of)
    won_a = won_b = 0
    for number, game in enumerate(games, start=1):
        if need in (won_a, won_b):
            raise ScoreError(f"Game {number} was played after the match was decided")
        try:
            validate_game(game)
        except ScoreError as err:
            raise ScoreError(f"Game {number}: {err}") from err
        if game.a > game.b:
            won_a += 1
        else:
            won_b += 1
    if need not in (won_a, won_b):
        raise ScoreError(f"The match isn't finished: the winner needs {_games(need)} in a best of {best_of}")
    return MatchScore(won_a, won_b)


def validate_quick(best_of: int, games_a: int, games_b: int) -> MatchScore:
    """Check a match entered as games won only: one side has exactly the games needed, the other fewer."""
    need = _games_to_win(best_of)
    if min(games_a, games_b) < 0:
        raise ScoreError("Games can't be negative")
    if max(games_a, games_b) != need:
        raise ScoreError(f"In a best of {best_of} the winner has exactly {_games(need)}")
    if min(games_a, games_b) >= need:
        raise ScoreError(f"{games_a}–{games_b} isn't possible: only one side can win {_games(need)}")
    return MatchScore(games_a, games_b)
