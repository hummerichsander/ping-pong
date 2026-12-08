"""Sign-in service: emails, rate limit, tokens and onboarding."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import LoginToken
from app.services import auth
from app.services.auth import AuthError, RateLimiter
from app.timeutil import utcnow
from tests.factories import make_player


def test_normalize_email():
    assert auth.normalize_email("  Ann@Uni-Heidelberg.DE ") == "ann@uni-heidelberg.de"


@pytest.mark.parametrize(
    ("email", "ok"),
    [
        ("x@uni-heidelberg.de", True),
        ("x@thphys.uni-heidelberg.de", True),
        ("X@UNI-HEIDELBERG.DE", True),
        ("x@evil-uni-heidelberg.de", False),
        ("x@uni-heidelberg.de.evil.com", False),
        ("x@notuni-heidelberg.de", False),
        ("x@gmail.com", False),
    ],
)
def test_domain_match(email, ok):
    assert auth.email_allowed(email, ["uni-heidelberg.de"]) is ok


def test_empty_domain_list_allows_all():
    assert auth.email_allowed("x@gmail.com", [])


@pytest.mark.parametrize("email", ["", "a", "a@b", "a b@c.de", "a@@c.de", "@c.de", "a@" + "b" * 250 + ".de"])
def test_invalid_emails(email):
    assert not auth.valid_email(email)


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


def test_token_roundtrip_stores_only_the_hash(db):
    raw = auth.create_token(db, " Ann@Uni-Heidelberg.de ", timedelta(minutes=30))
    row = db.scalar(select(LoginToken))
    assert row.token_hash != raw and raw not in row.token_hash
    assert len(row.token_hash) == 64
    assert row.email == "ann@uni-heidelberg.de"
    assert auth.consume_token(db, raw) == "ann@uni-heidelberg.de"


def test_token_single_use(db):
    raw = auth.create_token(db, "a@uni-heidelberg.de", timedelta(minutes=30))
    assert auth.consume_token(db, raw) == "a@uni-heidelberg.de"
    assert auth.consume_token(db, raw) is None


def test_peek_does_not_consume(db):
    raw = auth.create_token(db, "a@uni-heidelberg.de", timedelta(minutes=30))
    assert auth.peek_token(db, raw) == "a@uni-heidelberg.de"
    assert auth.consume_token(db, raw) == "a@uni-heidelberg.de"
    assert auth.peek_token(db, raw) is None


def test_token_expired(db):
    raw = auth.create_token(db, "a@uni-heidelberg.de", timedelta(minutes=-1))
    assert auth.peek_token(db, raw) is None
    assert auth.consume_token(db, raw) is None


def test_unknown_token(db):
    assert auth.consume_token(db, "nope") is None


def test_token_records_creator(db):
    admin = make_player(db, "Root")
    db.commit()
    auth.create_token(db, "a@uni-heidelberg.de", timedelta(days=7), created_by=admin)
    row = db.scalar(select(LoginToken))
    assert row.created_by_id == admin.id
    assert row.expires_at > utcnow() + timedelta(days=6)


def test_login_url_includes_sub_path_and_next(settings):
    settings.base_url = "https://example.de/pingpong/"
    assert auth.login_url(settings, "tok") == "https://example.de/pingpong/auth/confirm?token=tok"
    assert auth.login_url(settings, "tok", "/record?a=1") == (
        "https://example.de/pingpong/auth/confirm?token=tok&next=/record%3Fa%3D1"
    )
    assert auth.login_url(settings, "tok", "//evil.com").endswith("token=tok")


def test_onboard_creates_player(db):
    player = auth.onboard(db, "Ann@uni-heidelberg.de", "  Ann   Lee ", "mint", "wink")
    assert (player.email, player.display_name, player.name_key) == (
        "ann@uni-heidelberg.de",
        "Ann Lee",
        "ann lee",
    )
    assert (player.avatar_color, player.avatar_face) == ("mint", "wink")
    assert player.rating == 1000.0 and player.last_login_at is not None
    assert player.id is not None


@pytest.mark.parametrize("name", ["", "A", "   ", "x" * 25])
def test_onboard_name_length(db, name):
    with pytest.raises(AuthError, match="2 to 24"):
        auth.onboard(db, "a@uni-heidelberg.de", name, "mint", "wink")


def test_onboard_name_unique_ignoring_case(db):
    make_player(db, "Ann")
    db.commit()
    with pytest.raises(AuthError, match="taken"):
        auth.onboard(db, "other@uni-heidelberg.de", "ANN", "mint", "wink")


def test_onboard_rejects_unknown_colour_or_face(db):
    with pytest.raises(AuthError):
        auth.onboard(db, "a@uni-heidelberg.de", "Ann", "purple", "wink")
    with pytest.raises(AuthError):
        auth.onboard(db, "a@uni-heidelberg.de", "Ann", "mint", "angry")


def test_onboard_existing_email_refused(db):
    make_player(db, "Ann")
    db.commit()
    with pytest.raises(AuthError, match="already"):
        auth.onboard(db, "ann@uni-heidelberg.de", "Ann Two", "mint", "wink")


def test_find_player_skips_deleted(db):
    player = make_player(db, "Ann")
    db.commit()
    assert auth.find_player(db, "ANN@uni-heidelberg.de") is player
    player.deleted_at = utcnow()
    db.commit()
    assert auth.find_player(db, "ann@uni-heidelberg.de") is None
