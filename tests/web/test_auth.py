"""Sign-in routes: the whole flow, sessions, redirects, rate limit and the Origin check."""

import logging
import re
from datetime import timedelta
from typing import Annotated

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import cli
from app.models import LoginToken, Player
from app.timeutil import utcnow
from app.web.deps import get_current_user, require_admin, require_user
from tests.conftest import login
from tests.factories import make_player

EMAIL = "ann@uni-heidelberg.de"


def token_of(link: str) -> str:
    return re.search(r"token=([^&]+)", link).group(1)


def request_link(client, email=EMAIL, **extra):
    return client.post("/auth/login", data={"email": email, **extra}, follow_redirects=False)


@pytest.fixture
def probe(app):
    """Routes that need a user, an admin or just look at the user."""

    @app.get("/_probe/user")
    def user_page(user: Annotated[Player, Depends(require_user)]):
        return {"name": user.display_name}

    @app.get("/_probe/admin")
    def admin_page(user: Annotated[Player, Depends(require_admin)]):
        return {"admin": user.email}

    @app.get("/_probe/maybe")
    def maybe_page(user: Annotated[Player | None, Depends(get_current_user)]):
        return {"name": user.display_name if user else None}

    @app.post("/_probe/post")
    def post_page():
        return {"ok": True}


def test_full_flow(client, mailer, db):
    response = client.get("/auth/login")
    assert response.status_code == 200 and "Email me a link" in response.text

    response = request_link(client)
    assert response.status_code == 303 and response.headers["location"] == "/auth/sent"
    assert len(mailer.sent) == 1
    message = mailer.sent[0]
    assert message.to == EMAIL and message.link.startswith("/auth/confirm?token=")
    assert message.body.startswith("Hello,") and "http://testserver/auth/confirm" in message.body
    assert "check your inbox" in client.get("/auth/sent").text.lower()

    confirm = client.get(message.link)
    assert confirm.status_code == 200 and "Sign in</button>" in confirm.text

    response = client.post("/auth/confirm", data={"token": token_of(message.link)}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/auth/welcome"
    assert db.scalar(select(Player)) is None  # not created before onboarding
    assert "Join the ladder" in client.get("/auth/welcome").text

    response = client.post(
        "/auth/welcome",
        data={"name": "Ann", "color": "mint", "face": "wink"},
        follow_redirects=False,
    )
    assert response.status_code == 303 and response.headers["location"] == "/"
    player = db.scalar(select(Player))
    assert (player.email, player.display_name, player.avatar_color, player.avatar_face) == (
        EMAIL,
        "Ann",
        "mint",
        "wink",
    )
    cookie = response.headers["set-cookie"].lower()
    assert "spin_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "secure" not in cookie.replace("samesite", "")  # BASE_URL is http


def test_second_sign_in_goes_straight_home(client, mailer, db):
    login(client, EMAIL, "Ann")
    client.post("/auth/logout")
    request_link(client)
    link = mailer.sent[-1].link
    response = client.post("/auth/confirm", data={"token": token_of(link)}, follow_redirects=False)
    assert response.headers["location"] == "/"
    assert db.scalar(select(Player).where(Player.email == EMAIL)).last_login_at is not None
    assert db.scalar(select(Player).where(Player.email == EMAIL)).matches_played == 0


def test_log_in_helper_returns_player(client, probe):
    player = login(client, "bob@uni-heidelberg.de")
    assert player.display_name == "bob"
    assert client.get("/_probe/user").json() == {"name": "bob"}


def test_token_single_use(client, mailer):
    request_link(client)
    token = token_of(mailer.sent[0].link)
    first = client.post("/auth/confirm", data={"token": token}, follow_redirects=False)
    assert first.status_code == 303
    second = client.post("/auth/confirm", data={"token": token}, follow_redirects=False)
    assert second.status_code == 400 and "doesn't work" in second.text


def test_get_does_not_consume(client, mailer, db):
    request_link(client)
    link = mailer.sent[0].link
    for _ in range(3):
        assert client.get(link).status_code == 200
    assert db.scalar(select(LoginToken)).used_at is None
    response = client.post("/auth/confirm", data={"token": token_of(link)}, follow_redirects=False)
    assert response.status_code == 303


def test_token_expired(client, mailer, db):
    request_link(client)
    link = mailer.sent[0].link
    row = db.scalar(select(LoginToken))
    row.expires_at = utcnow()
    db.commit()
    assert client.get(link).status_code == 400
    response = client.post("/auth/confirm", data={"token": token_of(link)}, follow_redirects=False)
    assert response.status_code == 400 and "location" not in response.headers


def test_bad_or_missing_token(client):
    assert client.get("/auth/confirm?token=nope").status_code == 400
    assert client.get("/auth/confirm").status_code == 400
    assert client.post("/auth/confirm", data={}, follow_redirects=False).status_code == 400


def test_domain_rejected_openly(client, mailer):
    for bad in ("x@evil-uni-heidelberg.de", "x@gmail.com"):
        response = request_link(client, bad)
        assert response.status_code == 422 and "uni-heidelberg.de" in response.text
    assert mailer.sent == []
    assert request_link(client, "x@thphys.uni-heidelberg.de").status_code == 303


def test_invalid_email_rejected(client, mailer):
    response = request_link(client, "not-an-email")
    assert response.status_code == 422 and "valid email" in response.text
    assert mailer.sent == []


def test_no_account_enumeration(client, mailer, db):
    make_player(db, "Ann")
    db.commit()
    known = request_link(client, "ann@uni-heidelberg.de")
    known_page = client.get("/auth/sent").text
    unknown = request_link(client, "zed@uni-heidelberg.de")
    unknown_page = client.get("/auth/sent").text
    assert (known.status_code, known.headers["location"]) == (
        unknown.status_code,
        unknown.headers["location"],
    )
    assert len(mailer.sent) == 2
    # The page only echoes the address this browser typed; otherwise it reads the same.
    assert "ann@uni-heidelberg.de" in known_page
    assert known_page.replace("ann@", "x@") == unknown_page.replace("zed@", "x@")
    assert "30 minutes" in known_page


def test_rate_limit(client, mailer):
    codes = [request_link(client).status_code for _ in range(4)]
    assert codes == [303, 303, 303, 429]
    assert len(mailer.sent) == 3
    assert "Too many" in request_link(client).text
    # Another address from the same client is still fine.
    assert request_link(client, "bob@uni-heidelberg.de").status_code == 303


def test_ip_rate_limit(client, mailer):
    codes = [request_link(client, f"p{i}@uni-heidelberg.de").status_code for i in range(11)]
    assert codes == [303] * 10 + [429]


def test_next_param_safe(client, mailer):
    for evil in ("//evil.com", "https://evil.com", "/\\evil.com"):
        request_link(client, next=evil)
        link = mailer.sent[-1].link
        assert "next=" not in link
        client.app.state.email_limiter.clear()
        response = client.post(
            "/auth/confirm", data={"token": token_of(link), "next": evil}, follow_redirects=False
        )
        assert response.headers["location"].startswith("/auth/welcome")
        assert "evil" not in response.headers["location"]
    # A signed-in player given a hostile next lands on `/`.
    login(client, "cy@uni-heidelberg.de")
    for evil in ("//evil.com", "https://evil.com"):
        response = client.get("/auth/login", params={"next": evil}, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/"


def test_next_param_is_kept(client, mailer):
    request_link(client, next="/record?x=1")
    link = mailer.sent[0].link
    assert "next=/record%3Fx%3D1" in link
    response = client.post(
        "/auth/confirm", data={"token": token_of(link), "next": "/record?x=1"}, follow_redirects=False
    )
    assert response.headers["location"] == "/auth/welcome?next=/record%3Fx%3D1"
    response = client.post(
        "/auth/welcome",
        data={"name": "Ann", "color": "sky", "face": "cool", "next": "/record?x=1"},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/record?x=1"


def test_origin_check(client, probe):
    path = "/_probe/post"
    assert client.post(path).status_code == 200  # the fixture's default Origin
    for headers in (
        {"Origin": "http://evil.com"},
        {"Origin": "null"},
        {"Origin": "http://testserver.evil.com"},
        {"Referer": "http://evil.com/x"},
    ):
        response = TestClient(client.app).post(path, headers=headers)
        assert response.status_code == 403, headers
    assert TestClient(client.app).post(path).status_code == 403  # neither Origin nor Referer
    ok = TestClient(client.app).post(path, headers={"Referer": "http://testserver/some/page"})
    assert ok.status_code == 200
    # Safe methods never need it.
    assert TestClient(client.app).get("/auth/login").status_code == 200


def test_origin_check_covers_auth_posts(client):
    bare = TestClient(client.app)
    for path in ("/auth/login", "/auth/confirm", "/auth/welcome", "/auth/logout"):
        assert bare.post(path, data={}).status_code == 403, path


def test_origin_uses_base_url(tmp_path):
    from app.config import Settings
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        base_url="https://example.de/pingpong",
        secret_key="k",
        database_url=f"sqlite:///{tmp_path / 'o.db'}",
    )
    app = create_app(settings)

    @app.post("/p")
    def p():
        return {}

    c = TestClient(app, base_url="https://example.de")
    assert c.post("/p", headers={"Origin": "https://example.de"}).status_code == 200
    assert c.post("/p", headers={"Origin": "http://testserver"}).status_code == 403  # debug off


def test_origin_check_ignores_case(tmp_path):
    from app.config import Settings
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        base_url="HTTPS://Example.DE/PingPong",
        secret_key="k",
        database_url=f"sqlite:///{tmp_path / 'c.db'}",
    )
    app = create_app(settings)

    @app.post("/p")
    def p():
        return {}

    c = TestClient(app, base_url="https://example.de")
    assert c.post("/p", headers={"Origin": "https://example.de"}).status_code == 200
    assert c.post("/p", headers={"Origin": "https://EXAMPLE.de"}).status_code == 200
    assert c.post("/p", headers={"Referer": "https://example.de/PingPong/x"}).status_code == 200
    assert c.post("/p", headers={"Origin": "https://example.com"}).status_code == 403
    app.state.engine.dispose()


def test_welcome_without_pending_goes_to_login(client):
    response = client.get("/auth/welcome", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/auth/login"
    response = client.post("/auth/welcome", data={"name": "Ann"}, follow_redirects=False)
    assert response.headers["location"] == "/auth/login"


def test_welcome_errors_keep_input(client, mailer, db):
    make_player(db, "Taken")
    db.commit()
    request_link(client)
    client.post("/auth/confirm", data={"token": token_of(mailer.sent[0].link)})
    response = client.post("/auth/welcome", data={"name": "taken", "color": "rose", "face": "grin"})
    assert response.status_code == 422 and "That name is taken" in response.text
    assert 'value="taken"' in response.text
    assert re.search(r'value="rose" checked', response.text) and re.search(
        r'value="grin" checked', response.text
    )
    response = client.post("/auth/welcome", data={"name": "A", "color": "rose", "face": "grin"})
    assert response.status_code == 422 and "2 to 24" in response.text
    response = client.post(
        "/auth/welcome", data={"name": "Fine", "color": "rose", "face": "grin"}, follow_redirects=False
    )
    assert response.status_code == 303


def test_faces_fragment_follows_colour(client):
    response = client.get("/auth/faces", params={"color": "lilac", "face": "cool"})
    assert response.status_code == 200
    assert "<html" not in response.text and 'id="picker"' in response.text
    assert response.text.count('data-color="lilac"') == 9  # preview plus eight faces
    assert re.search(r'value="cool" checked', response.text)
    fallback = client.get("/auth/faces", params={"color": "nope"})
    assert fallback.text.count('data-color="orange"') == 9


def test_welcome_page_wires_htmx_with_url_for(client, mailer):
    request_link(client)
    client.post("/auth/confirm", data={"token": token_of(mailer.sent[0].link)})
    html = client.get("/auth/welcome").text
    assert 'hx-get="/auth/faces"' in html and 'hx-target="#picker"' in html
    assert 'action="/auth/welcome"' in html


def test_pages_use_root_path(tmp_path):
    from app.config import Settings
    from app.db import Base
    from app.main import create_app

    app = create_app(
        Settings(
            _env_file=None,
            debug=True,
            root_path="/pp",
            base_url="http://testserver/pp",
            database_url=f"sqlite:///{tmp_path / 'r.db'}",
        )
    )
    Base.metadata.create_all(app.state.engine)
    c = TestClient(app, headers={"Origin": "http://testserver"})
    html = c.get("/auth/login").text
    assert 'action="/pp/auth/login"' in html
    response = c.post("/auth/login", data={"email": EMAIL}, follow_redirects=False)
    assert response.headers["location"] == "/pp/auth/sent"


def test_require_user_redirects_with_next(client, probe):
    response = client.get("/_probe/user?tab=1", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/auth/login?next=/_probe/user%3Ftab%3D1"
    # Following the redirect keeps `next` in the form.
    assert 'name="next" value="/_probe/user?tab=1"' in client.get(response.headers["location"]).text


def test_require_user_htmx_gets_hx_redirect(client, probe):
    headers = {"HX-Request": "true", "HX-Current-URL": "http://testserver/record?opp=3"}
    response = client.get("/_probe/user", headers=headers, follow_redirects=False)
    assert response.status_code == 401
    assert "location" not in response.headers
    assert response.headers["hx-redirect"] == "/auth/login?next=/record%3Fopp%3D3"
    # Without HX-Current-URL the fragment's own path is used; a hostile one falls back to `/`.
    response = client.get("/_probe/user", headers={"HX-Request": "true"}, follow_redirects=False)
    assert response.headers["hx-redirect"] == "/auth/login?next=/_probe/user"
    headers["HX-Current-URL"] = "http://testserver//evil.com"
    response = client.get("/_probe/user", headers=headers, follow_redirects=False)
    assert response.headers["hx-redirect"] == "/auth/login?next=/"


def test_require_user_htmx_redirect_uses_root_path(tmp_path):
    from app.config import Settings
    from app.db import Base
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        debug=True,
        base_url="http://testserver/pp",
        root_path="/pp",
        secret_key="k",
        database_url=f"sqlite:///{tmp_path / 'r.db'}",
    )
    app = create_app(settings)
    Base.metadata.create_all(app.state.engine)

    @app.get("/frag")
    def frag(user: Annotated[Player, Depends(require_user)]):
        return {}

    c = TestClient(app)
    headers = {"HX-Request": "true", "HX-Current-URL": "http://testserver/pp/record"}
    response = c.get("/frag", headers=headers, follow_redirects=False)
    assert response.headers["hx-redirect"] == "/pp/auth/login?next=/record"
    app.state.engine.dispose()


def test_require_admin_is_404(client, probe, settings):
    assert client.get("/_probe/admin").status_code == 404  # anonymous
    login(client, "ann@uni-heidelberg.de")
    assert client.get("/_probe/admin").status_code == 404  # not an admin
    settings.admin_emails_raw = "Ann@uni-heidelberg.de"
    assert client.get("/_probe/admin").json() == {"admin": "ann@uni-heidelberg.de"}


def test_deleted_player_cookie_is_ignored(client, probe, db):
    player = login(client, EMAIL, "Ann")
    assert client.get("/_probe/maybe").json() == {"name": "Ann"}
    row = db.get(Player, player.id)
    row.deleted_at = utcnow()
    db.commit()
    assert client.get("/_probe/maybe").json() == {"name": None}
    assert client.get("/_probe/user", follow_redirects=False).status_code == 303


def test_logout_ends_session(client, probe):
    login(client, EMAIL, "Ann")
    assert client.get("/_probe/maybe").json() == {"name": "Ann"}
    response = client.post("/auth/logout", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert client.get("/_probe/maybe").json() == {"name": None}


def test_signed_in_user_shows_in_header(client, probe):
    login(client, EMAIL, "Ann")

    @client.app.get("/_probe/page")
    def page(request: Request, user: Annotated[Player | None, Depends(get_current_user)]):
        return client.app.state.templates.TemplateResponse(request, "dev/styleguide.html")

    html = client.get("/_probe/page").text
    assert "Your profile: Ann" in html


def test_cli_login_link_works(client, settings, db, capsys):
    settings.base_url = "http://testserver"
    code = cli.main(["login-link", "Someone@Example.org"], settings=settings)
    assert code == 0
    url = capsys.readouterr().out.strip()
    assert url.startswith("http://testserver/auth/confirm?token=")
    row = db.scalar(select(LoginToken))
    assert row.email == "someone@example.org"  # the domain check is skipped
    assert (row.expires_at - utcnow()).days >= 6
    path = url.removeprefix("http://testserver")
    assert client.get(path).status_code == 200
    response = client.post("/auth/confirm", data={"token": token_of(url)}, follow_redirects=False)
    assert response.headers["location"] == "/auth/welcome"


def test_cli_login_link_days_and_errors(settings, db, capsys):
    assert cli.main(["login-link", EMAIL, "--days", "1"], settings=settings) == 0
    assert db.scalar(select(LoginToken)).expires_at < utcnow() + timedelta(days=2)
    assert cli.main(["login-link", "nope"], settings=settings) == 1
    assert cli.main(["login-link", EMAIL, "--days", "0"], settings=settings) == 1


def test_no_smtp_link_appears_in_log(settings, tmp_path, caplog):
    from app.db import Base
    from app.main import create_app

    app = create_app(settings)  # real mailer: no SMTP_HOST, so the log one
    Base.metadata.create_all(app.state.engine)
    with (
        caplog.at_level(logging.WARNING, logger="app.mail"),
        TestClient(app, headers={"Origin": "http://testserver"}) as c,
    ):
        assert c.post("/auth/login", data={"email": EMAIL}, follow_redirects=False).status_code == 303
    assert "http://testserver/auth/confirm?token=" in caplog.text
    assert EMAIL in caplog.text
