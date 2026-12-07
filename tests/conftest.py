"""Shared fixtures: settings with a temporary SQLite file, the app, a client and a session."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base
from app.main import create_app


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
