import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.db import make_engine
from app.timeutil import from_local, local_today, to_local, utcnow


def make(**kwargs) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_missing_secret_key_raises_without_debug(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("DEBUG", raising=False)
    with pytest.raises(ValidationError):
        make()


def test_debug_falls_back_to_dev_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    assert make(debug=True).secret_key == "dev-insecure-key"
    assert make(secret_key="abc").secret_key == "abc"


def test_env_example_parses_but_needs_a_secret_key(monkeypatch):
    """A copied `.env.example` must not start the app with a shared, published secret."""
    example = Path(__file__).parents[1] / ".env.example"
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("DEBUG", raising=False)
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=example)
    settings = Settings(_env_file=example, secret_key="k")
    assert settings.base_url == "https://example.de/pingpong"


def test_old_email_settings_are_ignored(monkeypatch):
    """Nothing is emailed any more; leftover variables in an old `.env` don't stop the app."""
    for name in ("ADMIN_EMAILS", "ALLOWED_EMAIL_DOMAINS", "SMTP_HOST", "MAIL_FROM"):
        monkeypatch.setenv(name, "x")
    s = make(debug=True)
    assert not hasattr(s, "admin_emails") and not hasattr(s, "smtp_host")
    assert s.session_days == 365


def test_derived_properties():
    s = make(debug=True, base_url="https://example.de/pingpong")
    assert s.secure_cookies is True
    assert s.base_origin == "https://example.de"
    assert make(debug=True, base_url="http://localhost:8000").base_origin == "http://localhost:8000"
    assert make(debug=True, base_url="http://localhost:8000").secure_cookies is False
    assert s.summer_start == (4, 1)
    assert s.winter_start == (10, 1)
    assert str(s.tzinfo) == "Europe/Berlin"


def test_default_database_file():
    """The config default and the image's `ENV` name the same file."""
    assert make(debug=True).database_url.endswith("/itp-open.db")
    dockerfile = (Path(__file__).parents[1] / "Dockerfile").read_text()
    assert "DATABASE_URL=sqlite:////data/itp-open.db" in dockerfile


def test_time_helpers(settings):
    assert utcnow().tzinfo is None
    local = to_local(datetime(2026, 7, 1, 10, 0), settings)
    assert local.hour == 12 and local.utcoffset() is not None
    assert from_local(local, settings) == datetime(2026, 7, 1, 10, 0)
    assert from_local(datetime(2026, 1, 1, 12, 0), settings) == datetime(2026, 1, 1, 11, 0)
    assert isinstance(local_today(settings), date)


def test_engine_creates_dir(tmp_path):
    target = tmp_path / "nested" / "dir" / "x.db"
    engine = make_engine(f"sqlite:///{target}")
    with engine.connect():
        pass
    engine.dispose()
    assert target.parent.is_dir()


def test_sqlite_pragmas(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'p.db'}")
    for _ in range(2):  # fresh and reused pooled connections
        with engine.connect() as conn:
            raw = conn.connection.dbapi_connection
            assert raw.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert raw.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert raw.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
            assert raw.execute("PRAGMA synchronous").fetchone()[0] == 1
    engine.dispose()
    # a second pooled connection gets the pragmas too
    engine = make_engine(f"sqlite:///{tmp_path / 'q.db'}")
    with engine.connect() as c1, engine.connect() as c2:
        assert c2.connection.dbapi_connection is not c1.connection.dbapi_connection
        assert c2.connection.dbapi_connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    engine.dispose()


def test_alembic_current_runs(tmp_path):
    """Run from `tmp_path`, so a developer's `.env` in the repository isn't read."""
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "DEBUG")}
    env["DATABASE_URL"] = f"sqlite:///{tmp_path / 'data' / 'check.db'}"
    ini = Path(__file__).parents[1] / "alembic.ini"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ini), "current"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_admin_pair_required():
    """One of `ADMIN_NAME` and `ADMIN_PASSWORD` without the other is a configuration error."""
    with pytest.raises(ValidationError, match="ADMIN_NAME and ADMIN_PASSWORD must be set together"):
        make(debug=True, admin_name="Root")
    with pytest.raises(ValidationError, match="ADMIN_NAME and ADMIN_PASSWORD must be set together"):
        make(debug=True, admin_password="long enough")
    unset = make(debug=True)
    assert (unset.admin_name, unset.admin_password) == ("", "")


@pytest.mark.parametrize(
    "name", ["R", "x" * 25, "Former player", "  FORMER   Player ", " ", "former-1", " Former-42 "]
)
def test_admin_name_rules(name):
    with pytest.raises(ValidationError, match="ADMIN_NAME"):
        make(debug=True, admin_name=name, admin_password="long enough")


def test_admin_name_may_look_like_former_otherwise():
    """Only `former-<digits>`, a deleted account's key, is refused; other names with "former" are fine."""
    assert make(debug=True, admin_name="Former-X", admin_password="long enough").admin_name == "Former-X"


def test_admin_name_is_stored_cleaned():
    assert make(debug=True, admin_name="  Ada   Lovelace ", admin_password="long enough").admin_name == (
        "Ada Lovelace"
    )


def test_admin_password_rules():
    with pytest.raises(ValidationError, match="ADMIN_PASSWORD"):
        make(debug=True, admin_name="Root", admin_password="1234567")
    with pytest.raises(ValidationError, match="ADMIN_PASSWORD"):
        make(debug=True, admin_name="Root", admin_password="x" * 257)
    padded = make(debug=True, admin_name="Root", admin_password="  padded  ")
    assert padded.admin_password == "  padded  "
    assert "padded" not in repr(padded)


def test_admin_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("ADMIN_NAME", "Root")
    monkeypatch.setenv("ADMIN_PASSWORD", "long enough")
    settings = make(debug=True)
    assert (settings.admin_name, settings.admin_password) == ("Root", "long enough")


def test_suite_ignores_a_shell_exported_env_admin():
    """`conftest.no_env_admin` drops the pair: an exported `ADMIN_NAME` can't leak into the tests."""
    assert "ADMIN_NAME" not in os.environ and "ADMIN_PASSWORD" not in os.environ
    assert make(debug=True).admin_name == ""


def test_suite_ignores_a_local_env_file(tmp_path, monkeypatch):
    """`conftest.no_local_env_file`: a `.env` in the working directory, even with half a pair, is ignored."""
    (tmp_path / ".env").write_text("ADMIN_PASSWORD=only half of the pair\nPRIVACY_CONTACT=from the file\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEBUG", "1")
    get_settings.cache_clear()
    try:
        for settings in (Settings(debug=True), get_settings()):
            assert settings.admin_password == ""
            assert settings.privacy_contact != "from the file"
    finally:
        get_settings.cache_clear()
