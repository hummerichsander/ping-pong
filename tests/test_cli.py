"""The command line: seed and rebuild."""

import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app import cli
from app.models import GamePost, GameResponse, Match, Player, Token
from app.timeutil import utcnow
from tests.factories import make_player


@pytest.fixture
def run(settings):
    """Run the CLI against the test settings and return the exit code."""

    def _run(*argv, settings=settings):
        return cli.main(list(argv), settings)

    return _run


def _query(settings, statement):
    engine = create_engine(settings.database_url)
    try:
        with Session(engine) as db:
            return db.scalars(statement).all()
    finally:
        engine.dispose()


def test_seed_creates_players_and_matches(run, settings, capsys):
    assert run("seed", "--reset") == 0
    assert "14 players and 300 matches" in capsys.readouterr().out
    players = _query(settings, select(Player))
    matches = _query(settings, select(Match))
    assert len(players) == 14 and len(matches) == 300
    assert sorted(m.status for m in matches).count("disputed") == 2
    assert [m.status for m in matches].count("void") == 1
    quick = sum(not m.detailed for m in matches)
    assert 60 <= quick <= 120
    now = utcnow()
    assert all(now - timedelta(days=121) < m.played_at < now for m in matches)
    assert max(m.played_at for m in matches) - min(m.played_at for m in matches) > timedelta(days=100)
    assert all(p.matches_played >= 5 for p in players)
    assert sum(1 for p in players if p.contact) == 3
    assert sum(p.matches_played for p in players) == 2 * 297
    assert len({round(p.rating) for p in players}) > 8
    assert len(_query(settings, select(GamePost))) == 2 and len(_query(settings, select(GameResponse))) == 1


def _facts(settings):
    """Who played whom with which score, plus the player names; independent of the clock."""
    matches = _query(settings, select(Match).order_by(Match.id))
    names = _query(settings, select(Player.display_name).order_by(Player.id))
    return [
        (m.reporter_id, m.opponent_id, m.reporter_games, m.opponent_games, m.status) for m in matches
    ], names


def test_seed_is_deterministic(run, settings):
    run("seed", "--reset", "--matches", "40")
    first = _facts(settings)
    run("seed", "--reset", "--matches", "40")
    assert _facts(settings) == first
    run("seed", "--reset", "--matches", "40", "--seed", "8")
    assert _facts(settings) != first


def test_seed_options(run, settings):
    assert run("seed", "--reset", "--players", "6", "--matches", "30") == 0
    assert len(_query(settings, select(Player))) == 6
    assert len(_query(settings, select(Match))) == 30


def test_seed_guard(run, settings, capsys):
    release = settings.model_copy(update={"debug": False})
    assert run("seed", "--reset", settings=release) == 1
    assert "DEBUG" in capsys.readouterr().err
    assert not settings_db_exists(settings)
    assert run("seed", "--reset", "--force", settings=release) == 0
    assert len(_query(settings, select(Player))) == 14


def settings_db_exists(settings) -> bool:
    return os.path.exists(settings.database_url.removeprefix("sqlite:///"))


def test_seed_refuses_existing_players_without_reset(run, settings, capsys):
    assert run("seed", "--reset") == 0
    capsys.readouterr()
    assert run("seed") == 1
    assert "--reset" in capsys.readouterr().err
    assert len(_query(settings, select(Player))) == 14


def test_seed_without_reset_creates_missing_tables(run, settings):
    assert run("seed", "--matches", "20") == 0
    assert len(_query(settings, select(Match))) == 20


def test_seed_refuses_too_many_players(run, capsys):
    assert run("seed", "--reset", "--players", "99") == 1
    assert "--players" in capsys.readouterr().err


def test_rebuild_prints_matches_replayed_and_repairs(run, settings, capsys):
    run("seed", "--reset", "--matches", "50")
    capsys.readouterr()
    engine = create_engine(settings.database_url)
    with Session(engine) as db, db.begin():
        db.get(Player, 1).rating = 5.0
        db.get(Player, 1).wins = 99
    engine.dispose()
    assert run("rebuild") == 0
    assert capsys.readouterr().out.strip() == "Replayed 47 matches"
    assert _query(settings, select(Player.rating).where(Player.id == 1))[0] > 100
    assert _query(settings, select(func.sum(Player.wins)))[0] == 47


def test_python_dash_m_app_forwards_to_the_cli(settings, tmp_path):
    """Run from `tmp_path`, so a developer's `.env` in the repository isn't read."""
    root = str(Path(__file__).parents[1])
    env = {
        **os.environ,
        "DATABASE_URL": settings.database_url,
        "DEBUG": "1",
        "SECRET_KEY": "",
        "PYTHONPATH": root,
    }
    for argv in (["app", "seed", "--reset", "--matches", "12"], ["app.cli", "rebuild"]):
        done = subprocess.run(
            [sys.executable, "-m", *argv], env=env, cwd=tmp_path, capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stderr
    assert "Replayed 9 matches" in done.stdout


def test_cli_help_names_itp_open(run, capsys):
    with pytest.raises(SystemExit):
        run("--help")
    assert "ITP Open" in capsys.readouterr().out


@pytest.fixture
def tables(app):
    """The test database with its tables (what `alembic upgrade` gives a real one)."""
    return app


def _add_player(db, name="Ada", **kwargs):
    player = make_player(db, name, **kwargs)
    db.commit()
    return player


def test_cli_poster_link_lets_the_first_player_register(run, settings, tables, capsys):
    assert run("poster-link") == 0
    link = capsys.readouterr().out.strip()
    assert link.startswith("http://testserver/join?t=")
    assert run("poster-link") == 0 and capsys.readouterr().out.strip() == link  # the same poster
    with TestClient(tables, headers={"Origin": "http://testserver"}) as client:
        assert client.get(link.removeprefix("http://testserver"), follow_redirects=False).status_code == 303
        data = {"name": "Ada", "color": "sky", "face": "cool", "password": "correct horse"}
        response = client.post("/auth/welcome", data={**data, "password2": "correct horse"})
        assert response.status_code == 200
    assert run("make-admin", " ADA ") == 0
    assert "Ada is an admin" in capsys.readouterr().out
    with TestClient(tables, headers={"Origin": "http://testserver"}) as client:
        client.post("/auth/login", data={"name": "Ada", "password": "correct horse"})
        assert client.get("/admin").status_code == 200


def test_cli_poster_renew(run, settings, tables, capsys):
    run("poster-link")
    old = capsys.readouterr().out.strip()
    assert run("poster-link", "--renew") == 0
    new = capsys.readouterr().out.strip()
    assert new != old
    with TestClient(tables, headers={"Origin": "http://testserver"}) as client:
        assert client.get(old.removeprefix("http://testserver")).status_code == 400
        assert client.get(new.removeprefix("http://testserver"), follow_redirects=False).status_code == 303


def test_cli_reset_link_sets_a_password_once(run, settings, tables, db, capsys):
    _add_player(db, "Ada")
    assert run("reset-link", "ada") == 0
    link = capsys.readouterr().out.strip()
    assert link.startswith("http://testserver/auth/reset?t=")
    path = link.removeprefix("http://testserver")
    with TestClient(tables, headers={"Origin": "http://testserver"}) as client:
        assert client.get(path).status_code == 200
        data = {"t": path.split("t=")[1], "password": "brand new pass", "password2": "brand new pass"}
        assert client.post("/auth/reset", data=data, follow_redirects=False).status_code == 303
        assert client.post("/auth/reset", data=data).status_code == 400


def test_cli_reset_link_days(run, tables, db, capsys):
    _add_player(db, "Ada")
    assert run("reset-link", "Ada", "--days", "2") == 0
    capsys.readouterr()
    expires = db.scalar(select(Token.expires_at).where(Token.kind == "reset"))
    assert timedelta(days=1, hours=23) < expires - utcnow() < timedelta(days=2, minutes=1)
    assert run("reset-link", "Ada", "--days", "0") == 1


@pytest.mark.parametrize("command", ["make-admin", "reset-link"])
def test_cli_unknown_name(run, tables, db, capsys, command):
    gone = _add_player(db, "Gone", admin=False)
    gone.deleted_at = utcnow()
    db.commit()
    _add_player(db, "Ada")
    for name in ("Nobody", "Gone"):
        assert run(command, name) == 1
        assert "no player named" in capsys.readouterr().err
    db.expire_all()
    assert not any(p.is_admin for p in db.scalars(select(Player)))
    assert db.scalar(select(Token.id)) is None


def test_cli_reset_link_refuses_env_admin(run, settings, db, capsys):
    from app.services import admin as service

    env = settings.model_copy(update={"admin_name": "Root", "admin_password": "long enough"})
    service.ensure_env_admin(db, env)
    assert run("reset-link", "root", settings=env) == 1
    assert "set by ADMIN_PASSWORD" in capsys.readouterr().err
    assert db.scalar(select(func.count()).select_from(Token)) == 0


def test_cli_stops_on_half_an_env_admin(monkeypatch, capsys):
    from app.config import get_settings

    monkeypatch.setenv("DEBUG", "1")
    monkeypatch.setenv("ADMIN_NAME", "Root")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    get_settings.cache_clear()
    try:
        assert cli.main(["rebuild"]) == 2
    finally:
        get_settings.cache_clear()
    assert "ADMIN_NAME and ADMIN_PASSWORD must be set together" in capsys.readouterr().err
