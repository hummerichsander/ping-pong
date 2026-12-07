import ast
import re
from pathlib import Path

import pytest

from app.domain import scores
from app.domain.scores import GameScore, MatchScore, ScoreError


@pytest.mark.parametrize(
    ("a", "b"),
    [(11, 0), (0, 11), (11, 9), (9, 11), (11, 5), (12, 10), (10, 12), (13, 11), (24, 22), (99, 97)],
)
def test_validate_game_valid(a, b):
    assert scores.validate_game(GameScore(a, b)) is None


@pytest.mark.parametrize(
    ("a", "b", "message"),
    [
        (11, 10, "11–10 isn't finished: win by 2"),
        (10, 11, "10–11 isn't finished: win by 2"),
        (12, 11, "win by 2"),
        (10, 9, "a game goes to 11"),
        (0, 0, "draw"),
        (11, 11, "draw"),
        (10, 5, "a game goes to 11"),
        (-1, 11, "points are 0 to 99"),
        (100, 98, "points are 0 to 99"),
    ],
)
def test_validate_game_invalid(a, b, message):
    with pytest.raises(ScoreError, match=re.escape(message)):
        scores.validate_game(GameScore(a, b))


def test_validate_game_deuce():
    scores.validate_game(GameScore(12, 10))
    scores.validate_game(GameScore(10, 12))
    for a, b in [(13, 10), (14, 11), (11, 14), (15, 10), (12, 11), (11, 10)]:
        with pytest.raises(ScoreError):
            scores.validate_game(GameScore(a, b))


def test_validate_game_ends_at_11_when_the_loser_has_9_or_fewer():
    for a, b in [(11, 9), (9, 11), (12, 10), (14, 12)]:
        scores.validate_game(GameScore(a, b))
    for a, b in [(15, 3), (3, 15), (13, 2), (12, 9), (21, 0)]:
        with pytest.raises(ScoreError, match="reaches 11"):
            scores.validate_game(GameScore(a, b))
    with pytest.raises(ScoreError, match="exactly 2"):
        scores.validate_game(GameScore(13, 10))


def test_score_error_is_a_value_error():
    assert issubclass(ScoreError, ValueError)


def test_validate_detailed_best_of_1():
    assert scores.validate_detailed(1, [GameScore(11, 7)]) == MatchScore(1, 0)
    assert scores.validate_detailed(1, [GameScore(8, 11)]) == MatchScore(0, 1)


def test_validate_detailed_best_of_3():
    assert scores.validate_detailed(3, [GameScore(11, 5), GameScore(11, 7)]) == MatchScore(2, 0)
    games = [GameScore(11, 5), GameScore(7, 11), GameScore(9, 11)]
    assert scores.validate_detailed(3, games) == MatchScore(1, 2)


def test_validate_detailed_best_of_5():
    games = [GameScore(11, 5), GameScore(7, 11), GameScore(12, 10), GameScore(8, 11), GameScore(11, 9)]
    assert scores.validate_detailed(5, games) == MatchScore(3, 2)


def test_game_after_decision():
    games = [GameScore(11, 5), GameScore(11, 5), GameScore(11, 5)]
    with pytest.raises(ScoreError, match="Game 3 was played after the match was decided"):
        scores.validate_detailed(3, games)
    with pytest.raises(ScoreError, match="after the match was decided"):
        scores.validate_detailed(1, [GameScore(11, 5), GameScore(5, 11)])


def test_validate_detailed_unfinished():
    with pytest.raises(ScoreError, match="isn't finished"):
        scores.validate_detailed(3, [GameScore(11, 5)])
    with pytest.raises(ScoreError, match="isn't finished"):
        scores.validate_detailed(3, [])
    with pytest.raises(ScoreError, match="isn't finished"):
        scores.validate_detailed(3, [GameScore(11, 5), GameScore(5, 11)])


def test_validate_detailed_names_the_bad_game():
    with pytest.raises(ScoreError, match=re.escape("Game 2: 11–10 isn't finished: win by 2")):
        scores.validate_detailed(3, [GameScore(11, 5), GameScore(11, 10)])


def test_unknown_format():
    for best_of in (0, 2, 4, 7):
        with pytest.raises(ScoreError, match="best of 1, 3 or 5"):
            scores.validate_detailed(best_of, [GameScore(11, 5)])
        with pytest.raises(ScoreError, match="best of 1, 3 or 5"):
            scores.validate_quick(best_of, 1, 0)


@pytest.mark.parametrize(
    ("best_of", "a", "b"),
    [(1, 1, 0), (1, 0, 1), (3, 2, 0), (3, 2, 1), (3, 1, 2), (5, 3, 0), (5, 3, 2), (5, 1, 3)],
)
def test_validate_quick_valid(best_of, a, b):
    assert scores.validate_quick(best_of, a, b) == MatchScore(a, b)


@pytest.mark.parametrize(
    ("best_of", "a", "b"),
    [
        (1, 1, 1),
        (1, 0, 0),
        (1, 2, 0),
        (3, 1, 1),
        (3, 3, 0),
        (3, 2, 2),
        (3, 2, -1),
        (5, 2, 1),
        (5, 3, 3),
        (5, 4, 1),
    ],
)
def test_validate_quick_invalid(best_of, a, b):
    with pytest.raises(ScoreError):
        scores.validate_quick(best_of, a, b)


def test_game_score_is_frozen():
    with pytest.raises(AttributeError):
        GameScore(11, 5).a = 3  # type: ignore[misc]


def test_messages_say_one_game():
    with pytest.raises(ScoreError, match=re.escape("In a best of 1 the winner has exactly 1 game")) as err:
        scores.validate_quick(1, 0, 0)
    assert "1 games" not in str(err.value)
    with pytest.raises(ScoreError, match=re.escape("only one side can win 1 game")):
        scores.validate_quick(1, 1, 1)
    with pytest.raises(ScoreError, match=re.escape("the winner needs 1 game in a best of 1")):
        scores.validate_detailed(1, [])
    with pytest.raises(ScoreError, match=re.escape("the winner needs 2 games in a best of 3")):
        scores.validate_detailed(3, [])


def _imported_modules(source: str) -> set[str]:
    """Every module a source imports, with `from app import db` counted as `app.db`."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _is_banned(module: str) -> bool:
    root = module.split(".")[0]
    if root in {"sqlalchemy", "fastapi", "starlette"}:
        return True
    return module.startswith("app.") and not module.startswith("app.domain")


@pytest.mark.parametrize(
    "source",
    [
        "import sqlalchemy",
        "import os, sqlalchemy.orm",
        "from fastapi import Request",
        "from app import db",
        "from app.db import Base",
        "import app.models",
        "from app.services import ledger",
    ],
)
def test_purity_check_catches(source):
    assert any(_is_banned(m) for m in _imported_modules(source))


def test_domain_is_pure():
    root = Path(__file__).resolve().parents[2] / "app" / "domain"
    sources = sorted(root.glob("*.py"))
    assert len(sources) >= 5
    for path in sources:
        banned = sorted(m for m in _imported_modules(path.read_text()) if _is_banned(m))
        assert not banned, f"{path.name} imports {banned}, which the domain must not know"
