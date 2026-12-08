"""Base template, templating helpers and the styleguide page."""

import re
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.web.templating import ago, rating, signed
from tests.conftest import login

CSS = Path(__file__).parents[2] / "app" / "static" / "css" / "app.css"


def make_client(tmp_path, root_path: str = "", **overrides) -> TestClient:
    values = dict(
        _env_file=None,
        debug=True,
        base_url="http://testserver",
        database_url=f"sqlite:///{tmp_path / 'x.db'}",
    )
    app = create_app(Settings(**{**values, **overrides}))
    Base.metadata.create_all(app.state.engine)
    return TestClient(app, root_path=root_path)


def test_styleguide_renders_base(client):
    response = client.get("/_styleguide")
    assert response.status_code == 200
    html = response.text
    assert '<a class="skip-link" href="#main">' in html
    assert 'id="main"' in html
    assert 'class="topnav"' in html and 'class="tabbar"' in html
    assert "ITP Open" in html
    for needle in ("btn-primary", "ds", "panel", "seg", "stepper", "field"):
        assert re.search(rf'class="[^"]*\b{needle}\b', html), needle
    assert "Sign in" in html


def chrome_links(html: str) -> list[str]:
    """Every href in the header, footer and tab bar of a rendered page."""
    parts = re.findall(r"<header.*?</header>|<footer.*?</footer>|<nav class=\"tabbar\".*?</nav>", html, re.S)
    assert len(parts) == 3
    return re.findall(r'href="([^"]+)"', "".join(parts))


def test_styleguide_renders_every_link_signed_out_and_in(client):
    """`url_for` raises for a missing or misspelled route name, so this renders every nav link."""
    out = chrome_links(client.get("/_styleguide").text)
    for path in ("/", "/leaderboard", "/stats", "/awards", "/auth/login", "/about", "/privacy", "/semesters"):
        assert path in out, path
    assert "/admin" not in out
    player = login(client, "Ada")
    signed_in = chrome_links(client.get("/_styleguide").text)
    assert f"/players/{player.id}" in signed_in
    assert "/auth/login" not in signed_in
    for href in set(out + signed_in):
        if href.startswith("/") and not href.startswith("/static/"):
            assert client.get(href).status_code == 200, href


def test_landmarks_and_labels(client):
    html = client.get("/_styleguide").text
    assert '<main id="main" class="container" tabindex="-1">' in html
    assert 'aria-label="Main"' in html and 'aria-label="Footer"' in html
    assert html.count("<nav ") == 3
    assert len(set(re.findall(r'<nav [^>]*aria-label="([^"]+)"', html))) == 3  # distinct labels
    assert 'rel="manifest"' in html and 'rel="icon"' in html


def test_focus_ring_is_ball_orange_with_ink():
    css = CSS.read_text()
    assert "outline: 3px solid var(--ink); outline-offset: 2px; box-shadow: 0 0 0 7px var(--ball);" in css
    assert "outline: 3px solid var(--table)" not in css


def test_nav_url_is_gone(app):
    assert "nav_url" not in app.state.templates.env.globals


def test_styleguide_404_without_debug(tmp_path):
    with make_client(tmp_path, debug=False, secret_key="s") as client:
        assert client.get("/_styleguide").status_code == 404


def test_root_path_links(tmp_path):
    with make_client(tmp_path, root_path="/pp") as client:
        html = client.get("/_styleguide").text
    hrefs = re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)
    assert hrefs and all(h.startswith("/pp/static/") for h in hrefs)
    assert re.search(r'<script src="/pp/static/js/htmx.min.js" defer>', html)
    assert re.search(r'<script src="/pp/static/js/app.js" defer>', html)
    assert not re.search(r'(?:href|src)="/(?!pp/)[^"]*"', html)


def test_static_assets_served(client):
    for path in ("css/app.css", "css/fonts.css", "js/htmx.min.js", "js/app.js", "img/paper-grain.png"):
        assert client.get(f"/static/{path}").status_code == 200, path


def test_fonts_urls_are_relative(client):
    css = client.get("/static/css/fonts.css").text
    assert "url(/static" not in css
    for url in re.findall(r"url\(([^)]+)\)", css):
        assert url.startswith("../fonts/")
        assert client.get("/static/css/" + url).status_code == 200


def test_sprite_ids_unique(client):
    html = client.get("/_styleguide").text
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    for sprite_id in ("dots-5", "dots-6", "dots-7", "av-clip"):
        assert ids.count(sprite_id) == 1


def test_active_nav_item(client):
    html = client.get("/_styleguide").text
    assert html.count('aria-current="page"') == 2  # top nav and tab bar
    assert 'href="/play"' not in html  # "Play" is for signed-in players (tests/web/test_board.py)


def test_css_motion_guard():
    """Every @keyframes, `animation` and @view-transition sits inside the no-preference media query."""
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(), flags=re.S)
    stack: list[str] = []
    pos = 0
    seen = 0
    for match in re.finditer(r"[{}]", css):
        head = css[pos : match.start()]
        # Declarations that precede the next brace belong to the innermost open block.
        for hit in re.finditer(r"@keyframes|@view-transition|\banimation(?:-name)?\s*:", head):
            seen += 1
            assert any("prefers-reduced-motion: no-preference" in s for s in stack), hit.group()
        if match.group() == "{":
            selector = head.rsplit(";", 1)[-1].rsplit("}", 1)[-1].strip()
            stack.append(selector)
        else:
            stack.pop()
        pos = match.end()
    assert not stack
    assert seen >= 3


def test_filters():
    assert rating(1243.6) == "1244"
    assert rating(None) == "–"
    assert signed(17.6) == "+18"
    assert signed(-17.6) == "−18"
    assert signed(0.2) == "0"
    now = datetime(2026, 1, 10, 12, 0)
    assert ago(datetime(2026, 1, 10, 11, 59, 40), now) == "just now"
    assert ago(datetime(2026, 1, 10, 11, 55), now) == "5 min ago"
    assert ago(datetime(2026, 1, 10, 9, 0), now) == "3 h ago"
    assert ago(datetime(2026, 1, 8, 12, 0), now) == "2 d ago"
    assert ago(datetime(2025, 12, 13, 12, 0), now) == "4 w ago"


def test_template_filters_and_globals(app):
    env = app.state.templates.env
    assert env.filters["semester_label"]("2026W") == "WiSe 26/27"
    assert env.filters["semester_label"]("bogus") == "bogus"
    assert env.filters["local_dt"](datetime(2026, 7, 1, 10, 0)) == "01 Jul 2026, 12:00"
    assert env.globals["tiers"][0].name == "Bachelor Student"
    assert env.globals["awards"][0].code == "first_contact"
    assert env.globals["settings"] is app.state.settings
