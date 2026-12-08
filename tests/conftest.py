"""Shared fixtures: settings with a temporary SQLite file, the app, a client and a session."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.models import Player
from app.services import passwords


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings for tests: a temporary database file, debug on, `http://testserver`."""
    return Settings(
        _env_file=None,
        debug=True,
        base_url="http://testserver",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
    )


@pytest.fixture
def app(settings):
    """The app with all tables created from the models."""
    application = create_app(settings)
    Base.metadata.create_all(application.state.engine)
    yield application
    application.state.engine.dispose()


@dataclass
class Sent:
    """One message a `FakeMailer` was asked to send."""

    to: str
    subject: str
    body: str

    @property
    def link(self) -> str:
        """The first URL in the body, as a path with query (what a test client can request)."""
        url = re.search(r"https?://\S+", self.body)
        assert url, "no link in the message"
        parts = urlsplit(url.group())
        return parts.path + (f"?{parts.query}" if parts.query else "")


@dataclass
class FakeMailer:
    """A `Mailer` that keeps messages in `sent` instead of sending them."""

    sent: list[Sent] = field(default_factory=list)

    def send(self, to: str, subject: str, body: str) -> None:
        """Remember the message."""
        self.sent.append(Sent(to, subject, body))


@pytest.fixture
def mailer(app) -> FakeMailer:
    """A `FakeMailer` installed as `app.state.mailer`."""
    fake = FakeMailer()
    app.state.mailer = fake
    return fake


@pytest.fixture(autouse=True)
def cheap_hasher(monkeypatch):
    """Argon2 with minimal cost, so tests that hash passwords stay fast."""
    monkeypatch.setattr(passwords, "HASHER", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


@pytest.fixture
def client(app, mailer):
    """A test client that sends the Origin header the CSRF check expects; mail goes to `mailer`."""
    with TestClient(app, headers={"Origin": "http://testserver"}) as test_client:
        yield test_client


@pytest.fixture
def db(app):
    """A database session on the test database."""
    with app.state.sessionmaker() as session:
        yield session


def email_for(name: str) -> str:
    """The address `login` gives a player called `name`: lower case, spaces as dots, at the university."""
    return f"{name.strip().lower().replace(' ', '.')}@uni-heidelberg.de"


def login(
    client: TestClient,
    name: str,
    *,
    admin: bool = False,
    email: str | None = None,
    color: str = "orange",
    face: str = "happy",
) -> Player:
    """Sign `client` in as the player `name` through the real flow and return the `Player`.

    `email` defaults to `email_for(name)`. `admin=True` makes that address an admin before signing in. Rate
    limits are reset first, so tests can sign in many players.
    """
    app = client.app
    email = email or email_for(name)
    if admin:
        settings = app.state.settings
        known = [*settings.admin_emails, email.strip().lower()]
        settings.admin_emails_raw = ",".join(dict.fromkeys(known))
    app.state.email_limiter.clear()
    app.state.ip_limiter.clear()
    mailer = app.state.mailer
    before = len(mailer.sent)
    response = client.post("/auth/login", data={"email": email}, follow_redirects=False)
    assert response.status_code == 303, response.text
    link = mailer.sent[before].link
    token = re.search(r"token=([^&]+)", link).group(1)
    assert client.get(link).status_code == 200
    response = client.post("/auth/confirm", data={"token": token}, follow_redirects=False)
    assert response.status_code == 303, response.text
    if response.headers["location"].startswith("/auth/welcome"):
        data = {"name": name, "color": color, "face": face}
        response = client.post("/auth/welcome", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text
    with app.state.sessionmaker() as db:
        return db.scalar(select(Player).where(Player.name_key == name.strip().lower()))
