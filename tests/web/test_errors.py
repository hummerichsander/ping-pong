"""Error pages, the privacy page and the web manifest."""

import json
import re
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from app.web.deps import OriginCheckMiddleware
from tests.conftest import login
from tests.web.test_base import make_client

STATIC = Path(__file__).parents[2] / "app" / "static"


def add_routes(app):
    """Routes that fail on purpose, added after the app was built."""

    @app.get("/_boom")
    def boom():
        raise RuntimeError("secret detail xyzzy")

    @app.get("/_forbidden")
    def forbidden():
        raise HTTPException(status_code=403)

    @app.get("/_teapot")
    def teapot():
        raise HTTPException(status_code=418, detail="short and stout")


def test_404_is_a_styled_page(client):
    response = client.get("/no/such/page")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert "Ball out of bounds" in html
    assert 'class="oob-ball"' in html and 'class="topnav"' in html
    assert re.search(r'<a class="btn btn-primary" href="/">Back to the table</a>', html)


def test_404_signed_in_keeps_the_nav_state(client):
    login(client, "Ada")
    html = client.get("/no/such/page").text
    assert 'class="profile-link"' in html
    assert "Sign in" not in html


def test_404_root_path(tmp_path):
    with make_client(tmp_path, root_path="/pp") as client:
        html = client.get("/no/such/page").text
    hrefs = re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)
    assert hrefs and all(h.startswith("/pp/static/") for h in hrefs)
    assert not re.search(r'(?:href|src)="/(?!pp/)[^"]*"', html)


def test_404_motion_is_guarded():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / "app.css").read_text(), flags=re.S)
    anim = re.search(r"\.oob-ball \{ animation:", css)
    assert anim
    assert css.rfind("prefers-reduced-motion: no-preference", 0, anim.start()) > css.rfind(
        "}\n\n", 0, anim.start()
    )


def test_other_errors_are_unchanged(client):
    add_routes(client.app)
    assert client.get("/static/nope.css").headers["content-type"].startswith("application/json")
    htmx = client.get("/no/such/page", headers={"HX-Request": "true"})
    assert htmx.status_code == 404 and "Ball out of bounds" not in htmx.text
    assert client.get("/_teapot").json() == {"detail": "short and stout"}
    assert client.get("/me", follow_redirects=False).status_code == 303  # sign-in redirect keeps its Location
    assert client.get("/healthz").json() == {"status": "ok"}


def test_403_renders(client):
    add_routes(client.app)
    response = client.get("/_forbidden")
    assert response.status_code == 403
    assert "Foul serve" in response.text and 'class="topnav"' in response.text


def cross_site(client):
    """A browser on another site: no cookies, an Origin that isn't this site's."""
    return TestClient(client.app, headers={"Origin": "http://evil.com"})


def test_origin_403_page(client):
    calls = []

    @client.app.post("/_probe/post")
    def probe():
        calls.append(1)
        return {"ok": True}

    login(client, "Ada")
    other = TestClient(client.app)
    other.cookies.update(client.cookies)  # a signed-in browser whose request comes from another site
    for headers in ({"Origin": "http://evil.com"}, {"Referer": "http://evil.com/x"}, {}):
        response = other.post("/_probe/post", headers=headers)
        assert response.status_code == 403, headers
        assert response.headers["content-type"].startswith("text/html")
        assert "Foul serve" in response.text and 'class="topnav"' in response.text
        assert 'class="profile-link"' in response.text  # it runs inside the session: the signed-in header
    assert cross_site(client).post("/auth/login", data={}).status_code == 403
    assert calls == []  # the refused request never reached the route


def test_origin_403_plain_for_htmx(client):
    response = cross_site(client).post("/auth/login", data={}, headers={"HX-Request": "true"})
    assert response.status_code == 403
    assert response.text == "Forbidden: cross-site request"
    assert response.headers["content-type"].startswith("text/plain")


def test_origin_403_falls_back(client):
    client.app.state.templates = None  # rendering the page now fails
    response = cross_site(client).post("/auth/login", data={})
    assert response.status_code == 403 and response.text == "Forbidden: cross-site request"
    # A bare app with the middleware and no `page`.
    bare = Starlette(routes=[Route("/p", lambda request: PlainTextResponse("ok"), methods=["POST"])])
    bare.add_middleware(OriginCheckMiddleware, settings=client.app.state.settings)
    response = TestClient(bare).post("/p", headers={"Origin": "http://evil.com"})
    assert response.status_code == 403 and response.text == "Forbidden: cross-site request"
    assert TestClient(bare).post("/p", headers={"Origin": "http://testserver"}).status_code == 200
    # A page that returns None or raises also falls back.
    for page in (lambda request, status: None, lambda request, status: 1 / 0):
        wrapped = Starlette(routes=bare.routes)
        wrapped.add_middleware(OriginCheckMiddleware, settings=client.app.state.settings, page=page)
        response = TestClient(wrapped).post("/p", headers={"Origin": "http://evil.com"})
        assert response.status_code == 403 and response.text == "Forbidden: cross-site request"


def test_500_page(app, settings):
    add_routes(app)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_boom")
    assert response.status_code == 500
    assert "Net cord" in response.text and 'class="topnav"' in response.text


def test_500_no_trace(tmp_path):
    app = make_client(tmp_path, debug=False, secret_key="s").app
    add_routes(app)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_boom")
    assert response.status_code == 500
    assert (
        "Traceback" not in response.text
        and "xyzzy" not in response.text
        and "RuntimeError" not in response.text
    )


def test_500_shows_trace_with_debug(app):
    add_routes(app)
    with TestClient(app, raise_server_exceptions=False) as client:
        assert "xyzzy" in client.get("/_boom").text


def test_500_on_healthz_stays_json(app, monkeypatch):
    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(app.state.engine, "connect", broken)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/healthz")
    assert response.status_code == 500
    assert response.json() == {"status": "error"}


def test_privacy_page(client, settings):
    response = client.get("/privacy")
    assert response.status_code == 200
    html = response.text
    needles = ("Display name", "Password", "Avatar", "Matches", "Sign-in times", "Nothing else")
    for needle in (
        *needles,
        "How to reach me",
        "Up for a game?",
        "end of the day",
        "the next time anyone opens a page",
    ):
        assert needle in html, needle
    assert "no way to contact you" not in html


def test_privacy_names_the_operator(client, tmp_path):
    """The site is run by players, not the institute; the operator is named under "Who is responsible"."""

    def responsible(html: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.split("Who is responsible", 1)[1]))

    default = client.get("/privacy").text
    assert "not by the institute" in default
    # The default contact is plural and repeats "run this site"; the sentence must still read well.
    assert "the data on it are the responsibility of the players who run this site." in responsible(default)
    assert "not by the institute" in client.get("/").text  # the footer line
    with make_client(tmp_path, privacy_contact="Dr. Elo, room 4.12") as custom:
        text = responsible(custom.get("/privacy").text)
        assert "the data on it are the responsibility of Dr. Elo, room 4.12." in text
        assert "not by the institute" in custom.get("/about").text
    assert "not by the institute itself" in client.get("/about").text


def test_privacy_contact_from_settings(tmp_path):
    with make_client(tmp_path, privacy_contact="Dr. Elo, room 4.12") as client:
        assert "Dr. Elo, room 4.12" in client.get("/privacy").text


def test_privacy_shows_signed_in_user(client):
    login(client, "Ada")
    assert 'class="profile-link"' in client.get("/privacy").text


def test_manifest_is_valid_and_linked(client):
    html = client.get("/").text
    assert '<link rel="manifest" href="/static/manifest.webmanifest">' in html
    response = client.get("/static/manifest.webmanifest")
    assert response.status_code == 200
    manifest = json.loads(response.text)
    assert manifest["name"] == "ITP Open"
    assert manifest["description"] == "An independent table-tennis ladder for players at the ITP."
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"] == manifest["background_color"] == "#f4efe6"
    assert manifest["start_url"] == "../" and manifest["scope"] == "../"
    assert {i["sizes"] for i in manifest["icons"]} >= {"192x192", "512x512"}
    for icon in manifest["icons"]:
        assert not icon["src"].startswith("/")
        assert client.get(f"/static/{icon['src']}").status_code == 200, icon["src"]


def test_icons_are_square_pngs():
    for size in (192, 512):
        data = (STATIC / "img" / f"icon-{size}.png").read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert int.from_bytes(data[16:20], "big") == size == int.from_bytes(data[20:24], "big")
