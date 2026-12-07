"""The migration chain builds the same schema as the models."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db import Base, make_engine

ROOT = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    """The project's Alembic config with absolute paths, independent of the working directory."""
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return config


def test_upgrade_head_matches_models(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(alembic_config(), "head")
    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            assert compare_metadata(context, Base.metadata) == []
            assert set(inspect(connection).get_table_names()) >= set(Base.metadata.tables)
    finally:
        engine.dispose()


def test_downgrade_base_removes_tables(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = alembic_config()
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = make_engine(url)
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        engine.dispose()


def test_migrated_schema_enforces_checks_and_cascades(tmp_path, monkeypatch):
    """`compare_metadata` ignores CHECK constraints and `ondelete`; test them on the migrated file."""
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(alembic_config(), "head")
    engine = make_engine(url)
    player = (
        "INSERT INTO players (id, display_name, name_key, avatar_color, avatar_face, created_at, rating,"
        " matches_played, wins, losses, streak, best_streak)"
        " VALUES (:id, :n, :n, 'orange', 'happy', '2026-01-01', 1000, 0, 0, 0, 0, 0)"
    )
    match = (
        "INSERT INTO matches (id, reporter_id, opponent_id, best_of, reporter_games, opponent_games,"
        " detailed, played_at, created_at, status)"
        " VALUES (:id, :a, :b, :bo, 2, 0, 0, '2026-01-01', '2026-01-01', :st)"
    )
    try:
        with engine.begin() as conn:
            conn.execute(text(player), [{"id": 1, "n": "ada"}, {"id": 2, "n": "bob"}])
        for bad in (
            {"a": 1, "b": 1, "bo": 3, "st": "active"},
            {"a": 1, "b": 2, "bo": 2, "st": "active"},
            {"a": 1, "b": 2, "bo": 3, "st": "pending"},
        ):
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(text(match), {"id": 9, **bad})
        with engine.begin() as conn:
            conn.execute(text(match), {"id": 1, "a": 1, "b": 2, "bo": 3, "st": "active"})
            conn.execute(
                text(
                    "INSERT INTO games (match_id, number, reporter_points, opponent_points)"
                    " VALUES (1, 1, 11, 5)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO rating_changes (match_id, player_id, rating_before, rating_after, k,"
                    " won, played_at) VALUES (1, 1, 1000, 1020, 40, 1, '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO player_awards (player_id, code, match_id, earned_at)"
                    " VALUES (1, 'x', 1, '2026-01-01')"
                )
            )
            conn.execute(text("DELETE FROM matches WHERE id = 1"))
            for table in ("games", "rating_changes", "player_awards"):
                assert conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0
    finally:
        engine.dispose()
