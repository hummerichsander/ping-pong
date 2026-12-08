"""Shared fixtures: settings with a temporary SQLite file, the app, a client and a session."""

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base, write
from app.main import create_app
from app.models import Player
from app.services import auth, passwords


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings for tests: a temporary database file, debug on, `http://testserver`."""
    return Settings(
        _env_file=None,
        debug=True,
        base_url="http://testserver",
        admin_name="",
        admin_password="",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
    )


@pytest.fixture
def app(settings):
    """The app with all tables created from the models."""
    application = create_app(settings)
    Base.metadata.create_all(application.state.engine)
    yield application
    application.state.engine.dispose()


@pytest.fixture(autouse=True)
def no_env_admin(monkeypatch):
    """Drop `ADMIN_NAME` and `ADMIN_PASSWORD` exported in the shell, so no test sees them."""
    monkeypatch.delenv("ADMIN_NAME", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)


@pytest.fixture(autouse=True)
def no_local_env_file(monkeypatch):
    """Settings read no `.env` from the working directory (a developer's own); `_env_file=…` still works."""
    monkeypatch.setitem(Settings.model_config, "env_file", None)


@pytest.fixture(autouse=True)
def cheap_hasher(monkeypatch):
    """Argon2 with minimal cost, so tests that hash passwords stay fast."""
    monkeypatch.setattr(passwords, "HASHER", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


@pytest.fixture
def client(app):
    """A test client that sends the Origin header the CSRF check expects."""
    with TestClient(app, headers={"Origin": "http://testserver"}) as test_client:
        yield test_client


@pytest.fixture
def db(app):
    """A database session on the test database."""
    with app.state.sessionmaker() as session:
        yield session


def login(
    client: TestClient,
    name: str,
    *,
    admin: bool = False,
    password: str = "correct horse",
    color: str = "orange",
    face: str = "happy",
) -> Player:
    """Sign `client` in as the player `name` through the real flow and return the `Player`.

    A name no live player has yet registers through the poster link (`/join`, then `/auth/welcome`); a known
    name signs in at `/auth/login` with `password`. `admin=True` sets the admin flag in the database. Rate
    limits are reset first and the cookies cleared, so tests can switch between players.
    """
    app = client.app
    app.state.name_limiter.clear()
    app.state.ip_limiter.clear()
    client.cookies.clear()
    with app.state.sessionmaker() as db:
        known = auth.find_by_name(db, name) is not None
        raw = None if known else auth.poster_token(db)
    if known:
        response = client.post(
            "/auth/login", data={"name": name, "password": password}, follow_redirects=False
        )
        assert response.status_code == 303, response.text
    else:
        response = client.get(f"/join?t={raw}", follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/auth/welcome", response.text
        assert client.get("/auth/welcome").status_code == 200
        data = {"name": name, "color": color, "face": face, "password": password, "password2": password}
        response = client.post("/auth/welcome", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text
    with app.state.sessionmaker() as db:
        player = auth.find_by_name(db, name)
        if admin and not player.is_admin:
            with write(db):
                player.is_admin = True
        return player
