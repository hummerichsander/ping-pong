"""Sign-in service: names and passwords, rate limit, join tokens and registration."""

from datetime import timedelta

import pytest
from argon2 import PasswordHasher
from sqlalchemy import select

from app.models import Player, Token
from app.services import auth, passwords
from app.services.auth import AuthError, JoinLinkError, RateLimiter
from app.timeutil import utcnow
from tests.factories import make_player


def register(db, token_id, name="Ann", password="correct horse"):
    return auth.register(db, token_id, name, password, "sky", "cool")


@pytest.mark.parametrize(
    ("name", "key"), [(" ADA  ", "ada"), ("Ada   Lovelace", "ada lovelace"), ("\tBob\n", "bob")]
)
def test_name_key_trims_collapses_and_lowercases(name, key):
    assert auth.name_key(name) == key


def test_is_admin_needs_the_flag_and_a_live_account(db):
    assert not auth.is_admin(None)
    assert not auth.is_admin(make_player(db, "Plain"))
    admin = make_player(db, "Boss", admin=True)
    assert auth.is_admin(admin)
    admin.deleted_at = utcnow()
    assert not auth.is_admin(admin)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/record", "/record"),
        ("/profile/3?tab=awards", "/profile/3?tab=awards"),
        ("//evil.com", "/"),
        ("https://evil.com", "/"),
        ("/\\evil.com", "/"),
        ("javascript:alert(1)", "/"),
        ("/ok\r\nSet-Cookie: x=1", "/"),
        ("", "/"),
        (None, "/"),
    ],
)
def test_safe_next(value, expected):
    assert auth.safe_next(value) == expected


def test_rate_limiter_window():
    now = [0.0]
    limiter = RateLimiter(3, 900, clock=lambda: now[0])
    assert [limiter.hit("a") for _ in range(4)] == [True, True, True, False]
    assert limiter.hit("b")  # other keys are independent
    now[0] = 899
    assert not limiter.hit("a")
    now[0] = 901
    assert limiter.hit("a")


def test_rate_limiter_blocked_does_not_count():
    now = [0.0]
    limiter = RateLimiter(2, 900, clock=lambda: now[0])
    assert not limiter.blocked("a")
    assert not limiter.blocked("a")  # asking adds no hit
    assert limiter.hit("a") and limiter.hit("a")
    assert limiter.blocked("a")
    assert limiter.blocked("a")  # still two hits, not more
    assert not limiter.blocked("b")
    now[0] = 901  # old hits drop out of the window
    assert not limiter.blocked("a")
    assert limiter.hit("a")


def test_authenticate_accepts_the_name_in_any_case_and_spacing(db):
    ada = make_player(db, "Ada", password="correct horse")
    db.commit()
    assert auth.authenticate(db, " ADA  ", "correct horse").id == ada.id
    assert ada.last_login_at is not None


def test_authenticate_refuses_wrong_missing_and_deleted(db):
    make_player(db, "Ada", password="correct horse")
    make_player(db, "NoPass")
    gone = make_player(db, "Gone", password="correct horse")
    gone.deleted_at = utcnow()
    db.commit()
    assert auth.authenticate(db, "Ada", "wrong horse!") is None
    assert auth.authenticate(db, "Nobody", "correct horse") is None
    assert auth.authenticate(db, "NoPass", "") is None  # no password set: only a reset link gets in
    assert auth.authenticate(db, "Gone", "correct horse") is None


def test_authenticate_rehashes_an_outdated_hash(db, monkeypatch):
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    ada = make_player(db, "Ada")
    ada.password_hash = weak.hash("correct horse")
    db.commit()
    monkeypatch.setattr(passwords, "HASHER", PasswordHasher(time_cost=2, memory_cost=8, parallelism=1))
    assert auth.authenticate(db, "Ada", "correct horse") is not None
    assert not passwords.needs_rehash(ada.password_hash)
    assert passwords.verify(ada.password_hash, "correct horse")


def test_poster_token_is_stored_readably_and_reused(db):
    raw = auth.poster_token(db)
    assert auth.poster_token(db) == raw
    row = db.scalar(select(Token))
    assert (row.kind, row.plain, row.expires_at) == ("poster", raw, None)
    assert row.token_hash != raw and len(row.token_hash) == 64
    assert auth.join_token(db, raw).id == row.id


def test_renew_poster_kills_the_old_one(db):
    old = auth.poster_token(db)
    new = auth.renew_poster(db)
    assert new != old and auth.poster_token(db) == new
    assert auth.join_token(db, old) is None
    assert auth.join_token(db, new) is not None
    assert db.scalar(select(Token.id).where(Token.kind == "poster")) is not None


def test_invite_stores_only_the_hash(db):
    inviter = make_player(db, "Ada")
    raw = auth.create_invite(db, inviter)
    row = db.scalar(select(Token).where(Token.kind == "invite"))
    assert row.plain is None and row.token_hash != raw and raw not in row.token_hash
    assert row.created_by_id == inviter.id
    assert timedelta(minutes=14) < row.expires_at - utcnow() <= auth.INVITE_TTL


def test_invite_single_use(db):
    raw = auth.create_invite(db, make_player(db, "Ada"))
    token = auth.join_token(db, raw)
    assert token is not None
    assert auth.join_token(db, raw) is not None  # looking is free
    player = register(db, token.id)
    assert player.invited_by_id is not None
    assert auth.join_token(db, raw) is None
    with pytest.raises(JoinLinkError):
        register(db, token.id, name="Bob")
    assert db.scalar(select(Player).where(Player.name_key == "bob")) is None


def test_invite_expired(db):
    raw = auth.create_invite(db, make_player(db, "Ada"))
    token = db.scalar(select(Token).where(Token.kind == "invite"))
    token.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert auth.join_token(db, raw) is None
    assert auth.join_token_by_id(db, token.id) is not None  # checked at the scan only


def test_expiry_is_checked_at_the_scan_not_at_registration(db):
    raw = auth.create_invite(db, make_player(db, "Ada"))
    token = auth.join_token(db, raw)
    row = db.get(Token, token.id)
    row.expires_at = utcnow() - timedelta(minutes=1)  # the form took too long
    db.commit()
    assert register(db, token.id).display_name == "Ann"


def test_unknown_or_empty_token(db):
    assert auth.join_token(db, "nope") is None
    assert auth.join_token(db, "") is None


def test_reset_tokens_do_not_join(db):
    ada = make_player(db, "Ada")
    db.add(
        Token(
            kind="reset",
            token_hash=auth._hash("r"),
            player_id=ada.id,
            expires_at=utcnow() + timedelta(days=1),
        )
    )
    db.commit()
    assert auth.join_token(db, "r") is None


def test_join_url_includes_sub_path(settings):
    settings.base_url = "https://example.de/pingpong/"
    assert auth.join_url(settings, "abc") == "https://example.de/pingpong/join?t=abc"


def test_register_creates_player_with_a_hashed_password(db):
    token = auth.join_token(db, auth.poster_token(db))
    player = register(db, token.id, name="  Ann   Lee ")
    assert (player.display_name, player.name_key) == ("Ann Lee", "ann lee")
    assert (player.avatar_color, player.avatar_face) == ("sky", "cool")
    assert player.password_hash != "correct horse" and passwords.verify(player.password_hash, "correct horse")
    assert player.invited_by_id is None and not player.is_admin and player.last_login_at is not None
    assert auth.join_token(db, auth.poster_token(db)) is not None  # the poster is never used up


@pytest.mark.parametrize("name", ["A", "x" * 25, " "])
def test_register_name_length(db, name):
    token = auth.join_token(db, auth.poster_token(db))
    with pytest.raises(AuthError, match="2 to 24"):
        register(db, token.id, name=name)


def test_register_name_unique_ignoring_case_and_not_former_player(db):
    make_player(db, "Ann")
    token = auth.join_token(db, auth.poster_token(db))
    for name in ("ANN", " ann ", "Former player", "former  PLAYER"):
        with pytest.raises(AuthError, match="taken"):
            register(db, token.id, name=name)


def test_register_password_length(db):
    token = auth.join_token(db, auth.poster_token(db))
    for password in ("short", "x" * 257):
        with pytest.raises(AuthError, match="8 to 256"):
            register(db, token.id, password=password)
    assert db.scalar(select(Player.id)) is None


def test_register_rejects_unknown_colour_or_face(db):
    token = auth.join_token(db, auth.poster_token(db))
    with pytest.raises(AuthError):
        auth.register(db, token.id, "Ann", "correct horse", "plaid", "cool")
    with pytest.raises(AuthError):
        auth.register(db, token.id, "Ann", "correct horse", "sky", "nope")


def test_register_with_a_renewed_poster_refused(db):
    token = auth.join_token(db, auth.poster_token(db))
    auth.renew_poster(db)
    with pytest.raises(JoinLinkError):
        register(db, token.id)
    assert db.scalar(select(Player.id)) is None


def test_find_by_name_skips_deleted(db):
    player = make_player(db, "Ann")
    db.commit()
    assert auth.find_by_name(db, " ANN ").id == player.id
    player.name_key = "former-1"
    player.deleted_at = utcnow()
    db.commit()
    assert auth.find_by_name(db, "Ann") is None
    assert auth.find_by_name(db, "former-1") is None


def reset_for(db, name="Ada", password="old password", **kwargs):
    player = make_player(db, name, password=password)
    db.commit()
    return player, auth.create_reset(db, player, **kwargs)


def test_reset_sets_password_once_and_stamps_login(db):
    ada, raw = reset_for(db)
    assert auth.reset_password(db, raw, "brand new pass").id == ada.id
    assert passwords.verify(ada.password_hash, "brand new pass")
    assert not passwords.verify(ada.password_hash, "old password")
    assert ada.last_login_at is not None
    with pytest.raises(AuthError):
        auth.reset_password(db, raw, "another pass 1")
    assert passwords.verify(ada.password_hash, "brand new pass")


def test_reset_stores_only_the_hash(db):
    _, raw = reset_for(db)
    token = db.scalar(select(Token).where(Token.kind == "reset"))
    assert token.plain is None and token.token_hash != raw


def test_reset_replaces_older(db):
    ada, first = reset_for(db)
    second = auth.create_reset(db, ada)
    assert auth.reset_token(db, first) is None
    assert auth.reset_token(db, second) is not None
    assert len(db.scalars(select(Token).where(Token.kind == "reset")).all()) == 1


def test_reset_for_another_player_is_kept(db):
    _, first = reset_for(db, "Ada")
    _, second = reset_for(db, "Bob")
    assert auth.reset_token(db, first) and auth.reset_token(db, second)


def test_reset_expired(db):
    ada, raw = reset_for(db, ttl=timedelta(days=7))
    token = auth.reset_token(db, raw)
    token.expires_at = utcnow() - timedelta(minutes=1)  # 7 days and 1 minute old
    db.commit()
    assert auth.reset_token(db, raw) is None
    with pytest.raises(AuthError):
        auth.reset_password(db, raw, "brand new pass")
    assert passwords.verify(ada.password_hash, "old password")


def test_reset_deleted_player(db):
    ada, raw = reset_for(db)
    ada.deleted_at = utcnow()
    db.commit()
    assert auth.reset_token(db, raw) is None
    with pytest.raises(AuthError):
        auth.reset_password(db, raw, "brand new pass")


@pytest.mark.parametrize("raw", ["", "nope"])
def test_reset_token_unknown(db, raw):
    reset_for(db)
    assert auth.reset_token(db, raw) is None


def test_reset_token_ignores_other_kinds(db):
    host = make_player(db, "Host")
    db.commit()
    assert auth.reset_token(db, auth.create_invite(db, host)) is None
    assert auth.reset_token(db, auth.poster_token(db)) is None


def test_reset_short_password_changes_nothing(db):
    ada, raw = reset_for(db)
    with pytest.raises(AuthError):
        auth.reset_password(db, raw, "short")
    assert auth.reset_token(db, raw) is not None
    assert passwords.verify(ada.password_hash, "old password")


def test_reset_url_uses_base_url(settings):
    assert auth.reset_url(settings, "abc") == "http://testserver/auth/reset?t=abc"


def test_change_password(db):
    ada = make_player(db, "Ada", password="old password")
    auth.change_password(db, ada, "old password", "new password")
    assert passwords.verify(ada.password_hash, "new password")


@pytest.mark.parametrize(("current", "new"), [("wrong one", "new password"), ("old password", "short")])
def test_change_password_refused(db, current, new):
    ada = make_player(db, "Ada", password="old password")
    with pytest.raises(AuthError):
        auth.change_password(db, ada, current, new)
    assert passwords.verify(ada.password_hash, "old password")


def test_change_password_without_a_password_is_refused(db):
    ada = make_player(db, "Ada")
    with pytest.raises(AuthError):
        auth.change_password(db, ada, "", "new password")
    assert ada.password_hash is None
