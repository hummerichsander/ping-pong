"""Sign-in routes: join links, onboarding, name-and-password sign-in, sessions and the Origin check."""

import re
import time
from datetime import timedelta
from typing import Annotated

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Player, Token
from app.services import auth
from app.timeutil import utcnow
from app.web.deps import get_current_user, require_admin, require_user
from tests.conftest import login
from tests.factories import make_player

PASSWORD = "correct horse"


@pytest.fixture
def probe(app):
    """Routes that need a user, an admin or just look at the user."""

    @app.get("/_probe/user")
    def user_page(user: Annotated[Player, Depends(require_user)]):
        return {"name": user.display_name}

    @app.get("/_probe/admin")
    def admin_page(user: Annotated[Player, Depends(require_admin)]):
        return {"admin": user.display_name}

    @app.get("/_probe/maybe")
    def maybe_page(user: Annotated[Player | None, Depends(get_current_user)]):
        return {"name": user.display_name if user else None}

    @app.post("/_probe/post")
    def post_page():
        return {"ok": True}


def poster(client) -> str:
    """The poster's join path, as a scanned QR code leads to it."""
    with client.app.state.sessionmaker() as db:
        return f"/join?t={auth.poster_token(db)}"


def invite(client, inviter: str = "Host") -> str:
    """A fresh invite's join path from a player called `inviter` (made when missing)."""
    with client.app.state.sessionmaker() as db:
        host = auth.find_by_name(db, inviter)
        if host is None:
            host = make_player(db, inviter)
            db.commit()
        return f"/join?t={auth.create_invite(db, host)}"


def welcome_data(name="Ann", **extra):
    return {
        "name": name,
        "color": "sky",
        "face": "cool",
        "password": PASSWORD,
        "password2": PASSWORD,
        **extra,
    }


def sign_in(client, name="Ann", password=PASSWORD, **extra):
    return client.post(
        "/auth/login", data={"name": name, "password": password, **extra}, follow_redirects=False
    )


def test_join_flow_registers_and_signs_in(client, probe, db):
    response = client.get(poster(client), follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/auth/welcome"
    page = client.get("/auth/welcome")
    assert page.status_code == 200 and 'autocomplete="new-password"' in page.text
    assert "home screen" in page.text  # the one-time iPhone note
    response = client.post("/auth/welcome", data=welcome_data(), follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert client.get("/_probe/maybe").json() == {"name": "Ann"}
    ann = db.scalar(select(Player))
    assert ann.password_hash and ann.password_hash != PASSWORD and ann.invited_by_id is None
    # Signed out and back in with name and password.
    client.post("/auth/logout")
    assert client.get("/_probe/maybe").json() == {"name": None}
    response = sign_in(client)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert client.get("/_probe/maybe").json() == {"name": "Ann"}


def test_login_helper_registers_then_signs_in(client, probe):
    first = login(client, "Ann")
    assert first.id and client.get("/_probe/maybe").json() == {"name": "Ann"}
    again = login(client, "ANN")  # known name: signs in at /auth/login
    assert again.id == first.id
    other = login(client, "Bob", admin=True)
    assert other.is_admin and client.get("/_probe/maybe").json() == {"name": "Bob"}


def test_login_name_ignores_case_and_spaces(client, db):
    make_player(db, "Ada", password=PASSWORD)
    db.commit()
    response = sign_in(client, name=" ADA  ")
    assert response.status_code == 303


def test_login_failure_answer_is_the_same(client, db):
    make_player(db, "Ada", password=PASSWORD)
    make_player(db, "NoPass")
    db.commit()
    answers = [
        sign_in(client, "Ada", "wrong horse!"),
        sign_in(client, "Nobody", PASSWORD),
        sign_in(client, "NoPass", PASSWORD),
        sign_in(client, "", ""),
    ]
    assert {r.status_code for r in answers} == {422}
    assert all("That name and password don&#39;t match." in r.text for r in answers)


def test_failed_logins_limited_per_name(client, db):
    make_player(db, "Ada", password=PASSWORD)
    db.commit()
    for _ in range(auth.FAILS_PER_NAME):
        assert sign_in(client, "Ada", "wrong horse!").status_code == 422
    blocked = sign_in(client, "ada", PASSWORD)  # even the right password
    assert blocked.status_code == 429
    assert sign_in(client, "Other", "x").status_code == 422  # other names are not blocked
    client.app.state.name_limiter.clear()
    assert sign_in(client, "Ada", PASSWORD).status_code == 303


def test_failed_logins_limited_per_ip(client, db):
    make_player(db, "Ada", password=PASSWORD)
    db.commit()
    for i in range(auth.FAILS_PER_IP):
        assert sign_in(client, f"Nobody {i}", "x").status_code == 422
    assert sign_in(client, "Ada", PASSWORD).status_code == 429


def test_successful_logins_are_not_counted(client, db):
    make_player(db, "Ada", password=PASSWORD)
    db.commit()
    for _ in range(auth.FAILS_PER_NAME + 2):
        assert sign_in(client, "Ada").status_code == 303


def test_signed_in_login_page_goes_on(client):
    login(client, "Ann")
    response = client.get("/auth/login", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"


def test_login_form_uses_username_and_current_password(client):
    html = client.get("/auth/login").text
    assert 'autocomplete="username"' in html and 'autocomplete="current-password"' in html
    assert "email" not in html.lower()


def test_join_get_does_not_consume(client, db):
    path = invite(client)
    for _ in range(3):
        assert client.get(path, follow_redirects=False).status_code == 303
        client.cookies.clear()
    assert db.scalar(select(Token.used_at).where(Token.kind == "invite")) is None
    client.get(path)
    assert client.post("/auth/welcome", data=welcome_data(), follow_redirects=False).status_code == 303


def test_invite_single_use(client, db):
    path = invite(client)
    client.get(path)
    assert client.post("/auth/welcome", data=welcome_data(), follow_redirects=False).status_code == 303
    ann = auth.find_by_name(db, "Ann")
    host = auth.find_by_name(db, "Host")
    assert ann.invited_by_id == host.id
    client.cookies.clear()
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 400 and "doesn't work" in response.text


def test_invite_used_in_another_tab_refused_at_submit(client, db):
    path = invite(client)
    client.get(path)
    other = TestClient(client.app, headers={"Origin": "http://testserver"})
    other.get(path)
    assert other.post("/auth/welcome", data=welcome_data("Bob"), follow_redirects=False).status_code == 303
    response = client.post("/auth/welcome", data=welcome_data(), follow_redirects=False)
    assert response.status_code == 400 and auth.find_by_name(db, "Ann") is None


def test_invite_expired(client, db):
    path = invite(client)
    row = db.scalar(select(Token).where(Token.kind == "invite"))
    row.expires_at = utcnow() - auth.INVITE_TTL
    db.commit()
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 400 and "QR code" in response.text


def test_welcome_reload_after_invite_expiry_still_works(client, db):
    """The 15 minutes are checked at the scan only, so reopening a slow form later still shows it."""
    client.get(invite(client))  # scanned in time; the form is open
    row = db.scalar(select(Token).where(Token.kind == "invite"))
    row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert client.get("/auth/welcome").status_code == 200
    response = client.post("/auth/welcome", data=welcome_data(), follow_redirects=False)
    assert response.status_code == 303 and auth.find_by_name(db, "Ann") is not None


def test_renewed_poster_refused(client, db):
    path = poster(client)
    client.get(path)  # scanned; the form is open
    auth.renew_poster(db)
    assert client.get("/auth/welcome").status_code == 400
    response = client.post("/auth/welcome", data=welcome_data(), follow_redirects=False)
    assert response.status_code == 400 and auth.find_by_name(db, "Ann") is None
    assert client.get(path, follow_redirects=False).status_code == 400  # the old poster is dead


def test_poster_works_for_many_players(client, db):
    path = poster(client)
    for name in ("Ann", "Bob"):
        client.cookies.clear()
        client.get(path)
        assert (
            client.post("/auth/welcome", data=welcome_data(name), follow_redirects=False).status_code == 303
        )
    assert db.scalar(select(Token.used_at).where(Token.kind == "poster")) is None


@pytest.mark.parametrize("path", ["/join", "/join?t=", "/join?t=nope"])
def test_bad_or_missing_join_token(client, path):
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 400 and "QR code" in response.text


def test_join_when_signed_in_goes_home(client):
    path = poster(client)
    login(client, "Ann")
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"


def test_welcome_needs_a_recent_scan(client, monkeypatch):
    assert client.get("/auth/welcome").status_code == 400
    assert client.post("/auth/welcome", data=welcome_data()).status_code == 400
    client.get(poster(client))
    assert client.get("/auth/welcome").status_code == 200
    now = time.time()
    monkeypatch.setattr("app.web.auth.time.time", lambda: now + auth.JOIN_PENDING_S + 5)
    assert client.get("/auth/welcome").status_code == 400


def test_welcome_errors_keep_input(client, db):
    make_player(db, "Taken")
    db.commit()
    client.get(poster(client))
    response = client.post("/auth/welcome", data=welcome_data("taken", color="rose", face="grin"))
    assert response.status_code == 422 and "That name is taken" in response.text
    assert 'value="taken"' in response.text
    assert 'value="rose" checked' in response.text and 'value="grin" checked' in response.text
    response = client.post("/auth/welcome", data=welcome_data("A"))
    assert response.status_code == 422 and "2 to 24" in response.text
    response = client.post("/auth/welcome", data=welcome_data("Former player"))
    assert response.status_code == 422 and "taken" in response.text
    response = client.post("/auth/welcome", data=welcome_data(password="short", password2="short"))
    assert response.status_code == 422 and "8 to 256" in response.text
    response = client.post("/auth/welcome", data=welcome_data(password2="correct horsf"))
    assert response.status_code == 422 and "don&#39;t match" in response.text
    assert db.scalar(select(Player).where(Player.name_key == "ann")) is None
    assert client.post("/auth/welcome", data=welcome_data("Fine"), follow_redirects=False).status_code == 303


def test_welcome_error_on_its_field(client):
    client.get(poster(client))

    def flagged(html: str) -> dict[str, str]:
        """For each input with aria-invalid, its aria-describedby."""
        inputs = re.findall(r"<input [^>]*>", html)
        return {
            re.search(r'name="(\w+)"', tag).group(1): re.search(r'aria-describedby="([^"]*)"', tag).group(1)
            for tag in inputs
            if 'aria-invalid="true"' in tag
        }

    cases = (
        (welcome_data("A"), "name", "name-hint welcome-error"),
        (welcome_data(password="short", password2="short"), "password", "password-hint welcome-error"),
        (welcome_data(password2="correct horsf"), "password2", "welcome-error"),
    )
    for data, field, described in cases:
        response = client.post("/auth/welcome", data=data)
        assert response.status_code == 422, field
        assert flagged(response.text) == {field: described}, field
        assert response.text.count('id="welcome-error"') == 1
        # The error sits in that field's own block.
        block = re.search(rf'<div class="field">(?:(?!</div>).)*name="{field}".*?</div>', response.text, re.S)
        assert block and 'id="welcome-error"' in block.group(), field
    other = client.post("/auth/welcome", data=welcome_data(color="nope"))  # the avatar error names no field
    assert other.status_code == 422 and 'id="welcome-error"' in other.text
    assert flagged(other.text) == {} and "name-hint" in other.text
    assert "aria-invalid" not in client.get("/auth/welcome").text


def test_welcome_page_wires_htmx_with_url_for(client):
    client.get(poster(client))
    html = client.get("/auth/welcome").text
    assert 'hx-get="/auth/faces"' in html and 'hx-target="#picker"' in html
    assert 'action="/auth/welcome"' in html


def test_next_param_safe(client, db):
    make_player(db, "Ada", password=PASSWORD)
    db.commit()
    for evil in ("//evil.com", "https://evil.com", "/\\evil.com"):
        response = sign_in(client, "Ada", next=evil)
        assert response.status_code == 303 and response.headers["location"] == "/"
        client.post("/auth/logout")
    login(client, "cy")  # a signed-in player given a hostile next lands on `/`
    for evil in ("//evil.com", "https://evil.com"):
        response = client.get("/auth/login", params={"next": evil}, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/"


def test_next_param_is_kept_by_the_sign_in_form_only(client, db):
    make_player(db, "Ada", password=PASSWORD)
    db.commit()
    assert 'name="next" value="/record?x=1"' in client.get("/auth/login", params={"next": "/record?x=1"}).text
    response = sign_in(client, "Ada", next="/record?x=1")
    assert response.headers["location"] == "/record?x=1"
    client.post("/auth/logout")
    client.get(poster(client))  # onboarding has no next: it lands on `/`
    response = client.post("/auth/welcome", data=welcome_data(next="/record"), follow_redirects=False)
    assert response.headers["location"] == "/"


def test_session_renewed_on_visit(client, probe):
    login(client, "Ann")
    response = client.get("/_probe/maybe")
    cookie = response.headers["set-cookie"]
    assert "itp_open_session=" in cookie and "Max-Age=31536000" in cookie
    anonymous = TestClient(client.app).get("/_probe/maybe")
    assert "set-cookie" not in anonymous.headers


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
    for path in ("/auth/login", "/auth/welcome", "/auth/logout"):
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


def test_faces_fragment_follows_colour(client):
    response = client.get("/auth/faces", params={"color": "lilac", "face": "cool"})
    assert response.status_code == 200
    assert "<html" not in response.text and 'id="picker"' in response.text
    assert response.text.count('data-color="lilac"') == 9  # preview plus eight faces
    assert re.search(r'value="cool" checked', response.text)
    fallback = client.get("/auth/faces", params={"color": "nope"})
    assert fallback.text.count('data-color="orange"') == 9


def test_pages_use_root_path(tmp_path):
    from app.config import Settings
    from app.db import Base
    from app.main import create_app

    app = create_app(
        Settings(
            _env_file=None,
            debug=True,
            base_url="http://testserver/pp",
            database_url=f"sqlite:///{tmp_path / 'r.db'}",
        )
    )
    Base.metadata.create_all(app.state.engine)
    c = TestClient(app, root_path="/pp", headers={"Origin": "http://testserver"})
    assert 'action="/pp/auth/login"' in c.get("/auth/login").text
    with app.state.sessionmaker() as db:
        path = f"/join?t={auth.poster_token(db)}"
    response = c.get(path, follow_redirects=False)
    assert response.headers["location"] == "/pp/auth/welcome"
    assert 'action="/pp/auth/welcome"' in c.get("/auth/welcome").text
    response = c.post("/auth/welcome", data=welcome_data(), follow_redirects=False)
    assert response.headers["location"] == "/pp/"
    app.state.engine.dispose()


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
        secret_key="k",
        database_url=f"sqlite:///{tmp_path / 'r.db'}",
    )
    app = create_app(settings)
    Base.metadata.create_all(app.state.engine)

    @app.get("/frag")
    def frag(user: Annotated[Player, Depends(require_user)]):
        return {}

    c = TestClient(app, root_path="/pp")
    headers = {"HX-Request": "true", "HX-Current-URL": "http://testserver/pp/record"}
    response = c.get("/frag", headers=headers, follow_redirects=False)
    assert response.headers["hx-redirect"] == "/pp/auth/login?next=/record"
    app.state.engine.dispose()


def test_require_admin_is_404(client, probe, db):
    assert client.get("/_probe/admin").status_code == 404  # anonymous
    ann = login(client, "ann")
    assert client.get("/_probe/admin").status_code == 404  # not an admin
    db.get(Player, ann.id).is_admin = True  # the stored flag alone opens it
    db.commit()
    assert client.get("/_probe/admin").json() == {"admin": "ann"}
    db.get(Player, ann.id).deleted_at = utcnow()
    db.commit()
    assert client.get("/_probe/admin").status_code == 404


def test_deleted_player_cookie_is_ignored(client, probe, db):
    player = login(client, "Ann")
    assert client.get("/_probe/maybe").json() == {"name": "Ann"}
    row = db.get(Player, player.id)
    row.deleted_at = utcnow()
    db.commit()
    assert client.get("/_probe/maybe").json() == {"name": None}
    assert client.get("/_probe/user", follow_redirects=False).status_code == 303


def test_logout_ends_session(client, probe):
    login(client, "Ann")
    assert client.get("/_probe/maybe").json() == {"name": "Ann"}
    response = client.post("/auth/logout", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert client.get("/_probe/maybe").json() == {"name": None}


def test_signed_in_user_shows_in_header(client, probe):
    login(client, "Ann")

    @client.app.get("/_probe/page")
    def page(request: Request, user: Annotated[Player | None, Depends(get_current_user)]):
        return client.app.state.templates.TemplateResponse(request, "dev/styleguide.html")

    html = client.get("/_probe/page").text
    assert "Your profile: Ann" in html


def reset_path(client, name="Ada", password=PASSWORD, **kwargs) -> str:
    """A reset link path for a player (made, with a password, when missing)."""
    with client.app.state.sessionmaker() as db:
        player = auth.find_by_name(db, name)
        if player is None:
            player = make_player(db, name, password=password)
            db.commit()
        return f"/auth/reset?t={auth.create_reset(db, player, **kwargs)}"


def test_reset_flow_sets_password_once_and_signs_in(client, probe, db):
    path = reset_path(client)
    page = client.get(path)
    assert page.status_code == 200 and 'name="password2"' in page.text
    token = path.split("t=")[1]
    data = {"t": token, "password": "a new password", "password2": "a new password"}
    response = client.post("/auth/reset", data=data, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert client.get("/_probe/user").json() == {"name": "Ada"}
    assert sign_in(client, "Ada", "a new password").status_code == 303
    assert sign_in(client, "Ada", PASSWORD).status_code == 422
    assert client.post("/auth/reset", data=data).status_code == 400  # used up


def test_reset_get_does_not_consume(client, db):
    path = reset_path(client)
    for _ in range(3):
        assert client.get(path).status_code == 200
    assert db.scalar(select(Token.used_at).where(Token.kind == "reset")) is None


def test_reset_expired(client, db):
    path = reset_path(client)
    token = db.scalar(select(Token).where(Token.kind == "reset"))
    token.expires_at = utcnow() - timedelta(minutes=1)  # 7 days and 1 minute old
    db.commit()
    page = client.get(path)
    assert page.status_code == 400 and "doesn't work" in page.text
    token_value = path.split("t=")[1]
    data = {"t": token_value, "password": "a new password", "password2": "a new password"}
    assert client.post("/auth/reset", data=data).status_code == 400


def test_reset_deleted_player(client, db):
    path = reset_path(client)
    db.scalar(select(Player).where(Player.name_key == "ada")).deleted_at = utcnow()
    db.commit()
    assert client.get(path).status_code == 400


@pytest.mark.parametrize("path", ["/auth/reset", "/auth/reset?t=", "/auth/reset?t=nope"])
def test_reset_bad_or_missing_token(client, path):
    assert client.get(path).status_code == 400


def test_reset_replaces_older(client):
    first = reset_path(client)
    second = reset_path(client)
    assert client.get(first).status_code == 400
    assert client.get(second).status_code == 200


def test_reset_mismatch_and_short_keep_the_link(client, db):
    path = reset_path(client)
    token = path.split("t=")[1]
    for password, password2, text in [
        ("a new password", "another one", "match"),
        ("short", "short", "8 to 256"),
    ]:
        response = client.post("/auth/reset", data={"t": token, "password": password, "password2": password2})
        assert response.status_code == 422 and text in response.text
        assert f'value="{token}"' in response.text
        # Only the field the error concerns is marked: the repeat for a mismatch, the first for a short one.
        flagged = [
            re.search(r'name="(\w+)"', tag).group(1)
            for tag in re.findall(r"<input [^>]*>", response.text)
            if 'aria-invalid="true"' in tag
        ]
        assert flagged == (["password2"] if text == "match" else ["password"])
    assert client.get(path).status_code == 200
    assert sign_in(client, "Ada", PASSWORD).status_code == 303  # the old password still works
