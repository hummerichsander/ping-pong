"""`ensure_env_admin`: the global admin from `ADMIN_NAME` and `ADMIN_PASSWORD` (Decision 43)."""

import pytest
from sqlalchemy import func, select

from app.models import Player, Token
from app.services import admin as service
from app.services import auth, passwords
from tests.factories import make_player


@pytest.fixture
def env(settings):
    return settings.model_copy(update={"admin_name": "Ada Lovelace", "admin_password": "first password"})


def players_named(db, key):
    db.expire_all()
    return list(db.scalars(select(Player).where(Player.name_key == key)))


def test_unset_returns_none_and_writes_nothing(app, db, settings):
    assert service.ensure_env_admin(db, settings) is None
    assert db.scalar(select(func.count()).select_from(Player)) == 0


def test_creates_the_admin(app, db, env):
    row = service.ensure_env_admin(db, env)
    assert (row.display_name, row.name_key) == ("Ada Lovelace", "ada lovelace")
    assert (row.is_admin, row.avatar_color, row.avatar_face, row.invited_by_id) == (
        True,
        "orange",
        "happy",
        None,
    )
    assert passwords.verify(row.password_hash, "first password")
    assert auth.authenticate(db, "ADA  lovelace", "first password").id == row.id
    assert auth.is_env_admin(env, row)


def test_existing_player_becomes_env_admin(app, db, env):
    other = make_player(db, "ada  LOVELACE", password="old password")
    db.commit()
    row = service.ensure_env_admin(db, env)
    assert row.id == other.id
    players = players_named(db, "ada lovelace")
    assert [p.id for p in players] == [other.id]
    assert players[0].is_admin
    assert passwords.verify(players[0].password_hash, "first password")
    assert not passwords.verify(players[0].password_hash, "old password")


def test_deleted_namesake_is_not_matched(app, db, env):
    gone = make_player(db, "Ada Lovelace", password="old password")
    db.commit()
    from app.services import players as players_service

    players_service.delete_account(db, env.model_copy(update={"admin_name": ""}), gone)
    row = service.ensure_env_admin(db, env)
    assert row.id != gone.id
    db.expire_all()
    assert db.get(Player, gone.id).name_key == f"former-{gone.id}"
    assert not db.get(Player, gone.id).is_admin


def test_restart_with_the_same_password_keeps_the_hash(app, db, env):
    first = service.ensure_env_admin(db, env).password_hash
    again = service.ensure_env_admin(db, env)
    db.expire_all()
    assert db.get(Player, again.id).password_hash == first
    assert db.scalar(select(func.count()).select_from(Player)) == 1


def test_restart_with_a_new_password(app, db, env):
    row = service.ensure_env_admin(db, env)
    new = env.model_copy(update={"admin_password": "second password"})
    service.ensure_env_admin(db, new)
    db.expire_all()
    stored = db.get(Player, row.id).password_hash
    assert passwords.verify(stored, "second password")
    assert not passwords.verify(stored, "first password")


def test_restart_rehashes_an_outdated_hash(app, db, env, monkeypatch):
    row = service.ensure_env_admin(db, env)
    old = row.password_hash
    monkeypatch.setattr(passwords, "needs_rehash", lambda h: True)
    service.ensure_env_admin(db, env)
    db.expire_all()
    assert db.get(Player, row.id).password_hash != old
    assert passwords.verify(db.get(Player, row.id).password_hash, "first password")


def test_revoked_admin_is_restored_and_reset_links_dropped(app, db, env):
    row = service.ensure_env_admin(db, env)
    auth.create_reset(db, row)
    other = make_player(db, "Bob")
    db.commit()
    auth.create_reset(db, other)
    row.is_admin = False
    db.commit()
    service.ensure_env_admin(db, env)
    db.expire_all()
    assert db.get(Player, row.id).is_admin
    assert db.scalars(select(Token.player_id).where(Token.kind == "reset")).all() == [other.id]


def test_env_admin_key(settings, env):
    assert auth.env_admin_key(settings) is None
    assert auth.env_admin_key(env) == "ada lovelace"
    assert not auth.is_env_admin(settings, None)
