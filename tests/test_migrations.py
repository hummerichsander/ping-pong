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


def _at_0001(tmp_path, monkeypatch):
    """A migrated database at revision 0001, its URL and the Alembic config."""
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = alembic_config()
    command.upgrade(config, "0001")
    return url, config


def test_0002_backfills_admin_decided(tmp_path, monkeypatch):
    """At 0001 there is no `admin_decided`; the upgrade derives it like `decided_by_admin` does."""
    url, config = _at_0001(tmp_path, monkeypatch)
    player = (
        "INSERT INTO players (id, email, display_name, name_key, avatar_color, avatar_face, created_at,"
        " rating,"
        " matches_played, wins, losses, streak, best_streak)"
        " VALUES (:id, :e, :n, :n, 'orange', 'happy', '2026-01-01', 1000, 0, 0, 0, 0, 0)"
    )
    match = (
        "INSERT INTO matches (id, reporter_id, opponent_id, best_of, reporter_games, opponent_games,"
        " detailed,"
        " played_at, created_at, status, status_changed_at, status_changed_by_id)"
        " VALUES (:id, 1, 2, 3, 2, 0, 0, '2026-01-01', '2026-01-01', :st, :at, :by)"
    )
    rows = [
        {"id": 1, "st": "active", "at": None, "by": None},  # untouched
        {"id": 2, "st": "void", "at": "2026-01-02", "by": 3},  # an admin voided it
        {"id": 3, "st": "void", "at": "2026-01-02", "by": 1},  # the reporter withdrew it
        {"id": 4, "st": "disputed", "at": "2026-01-02", "by": 2},  # the opponent disputed it
        {"id": 5, "st": "active", "at": "2026-01-02", "by": 3},  # an admin reinstated it
        {"id": 6, "st": "active", "at": "2026-01-02", "by": None},  # a correction by a deleted admin row
    ]
    engine = make_engine(url)
    try:
        with engine.begin() as conn:
            for i, name in ((1, "ada"), (2, "bob"), (3, "root")):
                conn.execute(text(player), {"id": i, "n": name, "e": f"{name}@uni-heidelberg.de"})
            for row in rows:
                conn.execute(text(match), row)
            conn.execute(
                text(
                    "INSERT INTO login_tokens (token_hash, email, created_at, expires_at)"
                    " VALUES ('h', 'a@b.de', '2026-01-01', '2026-01-02')"
                )
            )
        command.upgrade(config, "head")
        with engine.connect() as conn:
            decided = dict(conn.execute(text("SELECT id, admin_decided FROM matches")).all())
            assert decided == {1: 0, 2: 1, 3: 0, 4: 0, 5: 1, 6: 1}
            assert conn.execute(text("SELECT COUNT(*) FROM players WHERE is_admin")).scalar() == 0
            names = {c["name"] for c in inspect(conn).get_columns("players")}
            assert "email" not in names and {"password_hash", "is_admin", "invited_by_id"} <= names
            assert "login_tokens" not in inspect(conn).get_table_names()
    finally:
        engine.dispose()


def test_0002_downgrade_restores_email_and_login_tokens(tmp_path, monkeypatch):
    url, config = _at_0001(tmp_path, monkeypatch)
    command.upgrade(config, "head")
    engine = make_engine(url)
    try:
        with engine.begin() as conn:  # rows that point at the tables the downgrade rebuilds
            for i, name in ((1, "ada"), (2, "bob")):
                conn.execute(
                    text(
                        "INSERT INTO players (id, display_name, name_key, avatar_color, avatar_face,"
                        " created_at,"
                        " rating, matches_played, wins, losses, streak, best_streak, invited_by_id)"
                        " VALUES (:id, :n, :n, 'orange', 'happy', '2026-01-01', 1000, 0, 0, 0, 0, 0, :by)"
                    ),
                    {"id": i, "n": name, "by": 1 if i == 2 else None},
                )
            conn.execute(
                text(
                    "INSERT INTO matches (id, reporter_id, opponent_id, best_of, reporter_games,"
                    " opponent_games, detailed, played_at, created_at, status)"
                    " VALUES (1, 1, 2, 3, 2, 0, 1, '2026-01-01', '2026-01-01', 'active')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO games (match_id, number, reporter_points, opponent_points)"
                    " VALUES (1, 1, 11, 5)"
                )
            )
    finally:
        engine.dispose()
    command.downgrade(config, "0001")
    engine = make_engine(url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM games")).scalar() == 1
        inspector = inspect(engine)
        assert {"email", "display_name"} <= {c["name"] for c in inspector.get_columns("players")}
        assert not {"password_hash", "is_admin", "invited_by_id"} & {
            c["name"] for c in inspector.get_columns("players")
        }
        assert "tokens" not in inspector.get_table_names() and "login_tokens" in inspector.get_table_names()
        assert {"admin_decided", "opponent_seen_at"}.isdisjoint(
            c["name"] for c in inspector.get_columns("matches")
        )
        with engine.begin() as conn:
            insert = (
                "INSERT INTO players (id, email, display_name, name_key, avatar_color, avatar_face,"
                " created_at,"
                " rating, matches_played, wins, losses, streak, best_streak)"
                " VALUES (:id, 'same@x.de', :n, :n, 'orange', 'happy', '2026-01-01', 1000, 0, 0, 0, 0, 0)"
            )
            conn.execute(text(insert), {"id": 10, "n": "cy"})
            with pytest.raises(IntegrityError):
                conn.execute(text(insert), {"id": 11, "n": "di"})  # email is unique again
    finally:
        engine.dispose()
    command.upgrade(config, "head")  # and up once more


PLAYER_0003 = (
    "INSERT INTO players (id, display_name, name_key, avatar_color, avatar_face, created_at, rating,"
    " matches_played, wins, losses, streak, best_streak)"
    " VALUES (:id, :n, :n, 'orange', 'happy', '2026-01-01', 1000, 0, 0, 0, 0, 0)"
)


def test_0003_upgrade_downgrade(tmp_path, monkeypatch):
    """The board adds a column and two tables; going back drops them and keeps every player."""
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = alembic_config()
    command.upgrade(config, "0002")
    engine = make_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(PLAYER_0003), [{"id": 1, "n": "ada"}, {"id": 2, "n": "bob"}])
        command.upgrade(config, "head")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM players WHERE contact IS NULL")).scalar() == 2
            conn.execute(text("UPDATE players SET contact = 'room 2.14' WHERE id = 1"))
            conn.execute(
                text(
                    "INSERT INTO game_posts (id, player_id, ends_at, created_at, updated_at)"
                    " VALUES (1, 1, '2026-01-02', '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO game_responses (post_id, player_id, created_at) VALUES (1, 2, '2026-01-01')"
                )
            )
        assert {"game_posts", "game_responses"} <= set(inspect(engine).get_table_names())
        indexes = {i["name"] for i in inspect(engine).get_indexes("game_posts")}
        assert "ix_game_posts_ends_at" in indexes
        command.downgrade(config, "0002")
        inspector = inspect(engine)
        assert not {"game_posts", "game_responses"} & set(inspector.get_table_names())
        assert "contact" not in {c["name"] for c in inspector.get_columns("players")}
        with engine.connect() as conn:
            assert conn.execute(text("SELECT name_key FROM players ORDER BY id")).scalars().all() == [
                "ada",
                "bob",
            ]
        command.upgrade(config, "head")
        assert "contact" in {c["name"] for c in inspect(engine).get_columns("players")}
    finally:
        engine.dispose()


def test_0003_cascades_and_unique(tmp_path, monkeypatch):
    """`compare_metadata` ignores `ondelete`; test the cascades and unique keys on the migrated file."""
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(alembic_config(), "head")
    engine = make_engine(url)
    post = (
        "INSERT INTO game_posts (id, player_id, ends_at, created_at, updated_at)"
        " VALUES (:id, :p, '2026-01-02', '2026-01-01', '2026-01-01')"
    )
    response = "INSERT INTO game_responses (post_id, player_id, created_at) VALUES (:post, :p, '2026-01-01')"
    try:
        with engine.begin() as conn:
            conn.execute(text(PLAYER_0003), [{"id": i, "n": f"p{i}"} for i in (1, 2, 3)])
            conn.execute(text(post), {"id": 1, "p": 1})
            conn.execute(text(post), {"id": 2, "p": 2})
            conn.execute(text(response), [{"post": 1, "p": 2}, {"post": 1, "p": 3}, {"post": 2, "p": 3}])
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text(post), {"id": 3, "p": 1})  # a second post for one player
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text(response), {"post": 1, "p": 2})  # the same response twice
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM game_posts WHERE id = 1"))
            left = conn.execute(text("SELECT post_id, player_id FROM game_responses")).all()
            assert left == [(2, 3)]  # the post's responses went with it
            conn.execute(text("DELETE FROM players WHERE id = 3"))
            assert conn.execute(text("SELECT COUNT(*) FROM game_responses")).scalar() == 0
            conn.execute(text("DELETE FROM players WHERE id = 2"))
            assert conn.execute(text("SELECT COUNT(*) FROM game_posts")).scalar() == 0
    finally:
        engine.dispose()


def test_tokens_table_checks_kind_and_hash(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'migrated.db'}")
    command.upgrade(alembic_config(), "head")
    engine = make_engine(f"sqlite:///{tmp_path / 'migrated.db'}")
    insert = "INSERT INTO tokens (kind, token_hash, created_at) VALUES (:k, :h, '2026-01-01')"
    try:
        with engine.begin() as conn:
            conn.execute(text(insert), {"k": "poster", "h": "a"})
        for bad in ({"k": "magic", "h": "b"}, {"k": "invite", "h": "a"}):
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(text(insert), bad)
    finally:
        engine.dispose()
