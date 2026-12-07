"""Rating arithmetic for one match. See docs/spec.md, section Ratings."""

START = 1000.0
PROVISIONAL_MATCHES = 5
_NEW_PLAYER_MATCHES = 10
_K_NEW = 40
_K_SETTLED = 24
_MARGIN_STEP = 0.15


def expected(ra: float, rb: float) -> float:
    """Expected score of a player rated `ra` against one rated `rb`, between 0 and 1."""
    return 1 / (1 + 10 ** ((rb - ra) / 400))


def k_factor(matches_before: int) -> int:
    """K for a player who has played `matches_before` counted matches before this one."""
    return _K_NEW if matches_before < _NEW_PLAYER_MATCHES else _K_SETTLED


def margin(games_w: int, games_l: int) -> float:
    """Margin multiplier: 1.0 for a one-game lead, plus 0.15 for each further game of lead."""
    return 1 + _MARGIN_STEP * (games_w - games_l - 1)


def deltas(r_w: float, r_l: float, n_w: int, n_l: int, games_w: int, games_l: int) -> tuple[float, float]:
    """Rating changes for a match as `(winner_delta, loser_delta)`.

    `r_w` and `r_l` are the ratings before the match, `n_w` and `n_l` the counted matches each player
    played before it. Each player has their own K, so the two changes need not cancel out.
    """
    m = margin(games_w, games_l)
    winner = k_factor(n_w) * m * (1 - expected(r_w, r_l))
    loser = k_factor(n_l) * m * (0 - expected(r_l, r_w))
    return winner, loser
