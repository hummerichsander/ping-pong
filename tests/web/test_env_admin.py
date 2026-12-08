"""The admin from `ADMIN_NAME` and `ADMIN_PASSWORD` over HTTP: start-up, sign-in and every refusal."""

import html
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.models import Match, Player, Token
from app.services import auth
from tests.factories import make_match, make_player

ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def env_settings(settings) -> Settings:
    return settings.model_copy(update={"admin_name": "Root", "admin_password": "root password"})


@pytest.fixture
def root(env_settings):
    """A client of an app started with the pair, signed in as the env admin."""
    application = create_app(env_settings)
    Base.metadata.create_all(application.state.engine)
    with TestClient(application, headers=ORIGIN) as client:
        response = client.post(
            "/auth/login", data={"name": "root", "password": "root password"}, follow_redirects=False
        )
        assert response.status_code == 303
        client.app_ = application
        yield client
    application.state.engine.dispose()


def db_of(client):
    return client.app_.state.sessionmaker()


def root_id(client):
    with db_of(client) as db:
        return auth.find_by_name(db, "Root").id


def test_start_creates_the_admin_who_can_sign_in(root):
    with db_of(root) as db:
        player = auth.find_by_name(db, "Root")
        assert player.is_admin
    assert root.get("/admin").status_code == 200


def test_start_without_tables_warns_and_runs(env_settings, caplog):
    application = create_app(env_settings)
    with (
        caplog.at_level(logging.WARNING, logger="app.main"),
        TestClient(application, headers=ORIGIN) as client,
    ):
        assert client.get("/healthz").status_code == 200
    assert "ADMIN_NAME" in caplog.text and "migrate or seed" in caplog.text
    application.state.engine.dispose()


def test_no_env_admin_by_default(client, db):
    assert db.scalar(select(Player.id)) is None


def test_settings_page_shows_notes_not_forms(root):
    page = root.get("/me").text
    assert 'name="name"' in page and " readonly" in page
    assert "Set by the server (ADMIN_NAME)." in page
    assert "This password is set by the server (ADMIN_PASSWORD)" in page
    assert 'name="current"' not in page
    assert "delete-dialog" not in page and "be deleted" in page
    assert 'id="password-h"' in page and 'id="delete-h"' in page


def test_rename_refused_but_case_and_spacing_allowed(root):
    response = root.post("/me", data={"name": "Rooster", "color": "orange", "face": "happy"})
    assert response.status_code == 422
    assert "This name is set by the server (ADMIN_NAME). Change it there." in html.unescape(response.text)
    with db_of(root) as db:
        assert auth.find_by_name(db, "Root").display_name == "Root"
    response = root.post(
        "/me", data={"name": " ROOT ", "color": "sky", "face": "wink"}, follow_redirects=False
    )
    assert response.status_code == 303
    with db_of(root) as db:
        player = auth.find_by_name(db, "root")
        assert (player.display_name, player.avatar_color, player.avatar_face) == ("ROOT", "sky", "wink")


def test_delete_refused_and_session_kept(root):
    response = root.post("/me/delete")
    assert response.status_code == 422
    assert "can&#39;t be deleted" in response.text or "can't be deleted" in response.text
    with db_of(root) as db:
        assert auth.find_by_name(db, "Root").deleted_at is None
    assert root.get("/me").status_code == 200


def test_password_change_refused_without_counting(root):
    data = {"current": "wrong wrong", "password": "another one", "password2": "another one"}
    for _ in range(7):
        response = root.post("/me/password", data=data)
        assert response.status_code == 422
        assert "set by the server (ADMIN_PASSWORD). Change it there and restart." in response.text
    with db_of(root) as db:
        player = auth.find_by_name(db, "Root")
        assert auth.authenticate(db, "Root", "root password").id == player.id


def test_admin_page_shows_it_as_fixed(root):
    with db_of(root) as db:
        make_player(db, "Bob")
        db.commit()
    page = root.get("/admin").text
    assert "set by the server" in page
    reset_select = page.split('id="reset-player"')[1].split("</select>")[0]
    assert "Bob" in reset_select and "Root" not in reset_select
    remove_select = page.split('id="merge-remove"')[1].split("</select>")[0]
    assert "Bob" in remove_select and "Root" not in remove_select
    assert "Root" in page.split('id="merge-keep"')[1].split("</select>")[0]


def test_cannot_revoke_reset_or_merge_it_away(root):
    with db_of(root) as db:
        bob = make_player(db, "Bob", admin=True, password="bob password")
        db.commit()
        bob_id = bob.id
    rid = root_id(root)
    with TestClient(root.app_, headers=ORIGIN) as client:
        assert client.post("/auth/login", data={"name": "bob", "password": "bob password"}).status_code == 200
        response = client.post("/admin/admins", data={"player_id": rid, "grant": "0"})
        assert response.status_code == 422
        assert "Root's admin rights are set by the server (ADMIN_NAME)" in html.unescape(response.text)
        response = client.post("/admin/resets", data={"player": rid})
        assert response.status_code == 422
        assert "Root's password is set by the server (ADMIN_PASSWORD)" in html.unescape(response.text)
        response = client.post("/admin/merge", data={"keep": bob_id, "remove": rid})
        assert response.status_code == 422
        assert "Root is set by the server (ADMIN_NAME) and can't be merged away" in html.unescape(
            response.text
        )
    with db_of(root) as db:
        assert db.get(Player, rid).is_admin and db.get(Player, rid).deleted_at is None
        assert db.scalar(select(Token.id).where(Token.kind == "reset")) is None


def test_merge_into_the_env_admin_works(root):
    with db_of(root) as db:
        bob = make_player(db, "Bob", admin=False)
        carl = make_player(db, "Carl")
        make_match(db, bob, carl)
        db.commit()
        bob_id = bob.id
    rid = root_id(root)
    response = root.post("/admin/merge", data={"keep": rid, "remove": bob_id}, follow_redirects=False)
    assert response.status_code == 303
    with db_of(root) as db:
        assert db.get(Player, bob_id).deleted_at is not None
        assert db.scalar(select(Match.id).where(Match.reporter_id == rid)) is not None
        assert db.get(Player, rid).is_admin
