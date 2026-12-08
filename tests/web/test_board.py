"""The board on /play and Home: access, forms, the badge and expiry (Decisions 44 to 50)."""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.models import GamePost, GameResponse, Player
from app.timeutil import utcnow
from tests.conftest import login
from tests.factories import make_player

ORIGIN = {"Origin": "http://testserver"}
EVIL = {"Origin": "https://evil.example"}


def browser(client, name):
    """Another browser, signed in as `name` (registered through the poster link if it is new)."""
    other = TestClient(client.app, headers=ORIGIN)
    login(other, name)
    return other


def rows(db, model) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model))


def post_id(db, name) -> int:
    db.expire_all()
    return db.scalar(select(GamePost.id).join(Player).where(Player.display_name == name))


def badge(html):
    """(href, aria-label) of the board badge in the header, or None."""
    found = re.search(r'<a class="badge-link" href="([^"]+)" aria-label="([^"]+in for your game)"', html)
    return found.groups() if found else None


@pytest.fixture
def ada(client):
    """Ada, signed in on `client`, with a post."""
    login(client, "Ada")
    response = client.post(
        "/play", data={"when": "now", "note": "Table 2, any level"}, follow_redirects=False
    )
    assert response.status_code == 303
    return response


def test_play_needs_sign_in(client, db):
    response = client.get("/play", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/auth/login?next=/play"
    for path, data in (
        ("/play", {"when": "now"}),
        ("/play/delete", {}),
        ("/play/1/in", {}),
        ("/play/1/out", {}),
    ):
        response = client.post(path, data=data, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"].startswith("/auth/login"), path
    assert rows(db, GamePost) == 0 and rows(db, GameResponse) == 0


def test_home_hides_posts_when_signed_out(client, ada):
    text = "Table 2, any level"
    assert text in client.get("/").text
    assert text in client.get("/play").text
    client.cookies.clear()
    assert text not in client.get("/").text
    assert "Up for a game?" not in client.get("/").text
    assert text not in client.get("/play", follow_redirects=True).text


def test_board_posts_need_origin(client, db, ada):
    bob = browser(client, "Bob")
    ada_post = post_id(db, "Ada")
    before = (rows(db, GamePost), rows(db, GameResponse))
    for path in (f"/play/{ada_post}/in", f"/play/{ada_post}/out", "/play/delete", "/play"):
        response = bob.post(path, data={"when": "now"}, headers=EVIL)
        assert response.status_code == 403, path
    ada_client = client  # still signed in as Ada: the same checks for her own forms
    assert ada_client.post("/play/delete", headers=EVIL).status_code == 403
    assert (rows(db, GamePost), rows(db, GameResponse)) == before
    assert client.post("/play", data={"when": "now", "note": "x"}, headers=EVIL).status_code == 403


def test_back_is_allow_listed(client, db, ada):
    bob = browser(client, "Bob")
    ada_post = post_id(db, "Ada")
    home = bob.post(f"/play/{ada_post}/in", data={"back": "home"}, follow_redirects=False)
    assert home.headers["location"] == f"/#post-{ada_post}"
    for back in ("//evil.example", "https://evil.example", "/", "HOME"):
        response = bob.post(f"/play/{ada_post}/out", data={"back": back}, follow_redirects=False)
        assert response.headers["location"] == f"/play#post-{ada_post}", back
    taken = client.post("/play/delete", data={"back": "home"}, follow_redirects=False)
    assert taken.headers["location"] == "/"
    again = bob.post(f"/play/{ada_post}/out", follow_redirects=False)
    assert again.headers["location"] == "/play"  # the post is gone: no anchor


def test_save_and_take_down(client, db, ada):
    assert ada.headers["location"] == f"/play#post-{post_id(db, 'Ada')}"
    page = client.get("/play").text
    assert "Your post" in page and 'value="Table 2, any level"' in page and ">Update<" in page
    assert "Nobody else is up for a game yet today." in page
    # changing it keeps the one post
    client.post("/play", data={"when": "later", "start": "23:58", "until": "", "note": "  later  "})
    assert rows(db, GamePost) == 1
    form = client.get("/play").text
    assert 'value="23:58"' in form and 'value="later"' in form
    response = client.post("/play/delete", follow_redirects=False)
    assert response.headers["location"] == "/play" and rows(db, GamePost) == 0
    assert ">Post<" in client.get("/play").text


def test_board_badge_counts_and_clears(client, db, ada):
    bob, cy = browser(client, "Bob"), browser(client, "Cy")
    ada_post = post_id(db, "Ada")
    assert badge(client.get("/").text) is None
    bob.post(f"/play/{ada_post}/in")
    cy.post(f"/play/{ada_post}/in")
    assert badge(client.get("/").text) == ("/play", "2 players are in for your game")
    assert badge(client.get("/").text) == ("/play", "2 players are in for your game")  # Home keeps it
    assert badge(bob.get("/").text) is None  # not the poster's
    assert badge(client.get("/play").text) is None  # this answer clears it
    assert badge(client.get("/").text) is None
    # out and in again is new
    bob.post(f"/play/{ada_post}/out")
    bob.post(f"/play/{ada_post}/in")
    assert badge(client.get("/").text) == ("/play", "1 player is in for your game")


def test_expired_post_deleted_on_next_request(client, db, ada):
    db.expire_all()
    post = db.scalar(select(GamePost))
    post.ends_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert rows(db, GamePost) == 1
    client.cookies.clear()
    assert client.get("/about").status_code == 200
    assert rows(db, GamePost) == 0


def test_join_gone_post_says_game_off(client, db, ada):
    bob = browser(client, "Bob")
    ada_post = post_id(db, "Ada")
    client.post("/play/delete")
    response = bob.post(f"/play/{ada_post}/in", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/play?gone=1"
    assert "That game is off." in bob.get("/play?gone=1").text
    assert "That game is off." not in bob.get("/play").text
    assert rows(db, GameResponse) == 0


def test_own_post_has_no_join_button(client, db, ada):
    ada_post = post_id(db, "Ada")
    page = client.get("/play").text
    assert f"/play/{ada_post}/in" not in page and f"/play/{ada_post}/out" not in page
    response = client.post(f"/play/{ada_post}/in")
    assert response.status_code == 422 and "your own game" in response.text
    assert rows(db, GameResponse) == 0


def test_post_form_error_on_its_field(client, db):
    login(client, "Ada")
    response = client.post("/play", data={"when": "later", "start": "23:00", "until": "22:00", "note": "hi"})
    assert response.status_code == 422
    html = response.text
    assert "The end must be after the start." in html
    assert re.search(r'<input id="until"[^>]*aria-invalid="true"', html)
    assert 'aria-describedby="until-hint until-error"' in html
    assert html.count('aria-invalid="true"') == 1
    assert 'value="23:00"' in html and 'value="22:00"' in html and 'value="hi"' in html
    assert rows(db, GamePost) == 0
    too_long = client.post("/play", data={"when": "now", "note": "x" * 141})
    assert too_long.status_code == 422
    assert re.search(r'<input id="note"[^>]*aria-invalid="true"', too_long.text)


def test_record_link_preselects(client, db, ada):
    bob = browser(client, "Bob")
    ada_id = post_id(db, "Ada")
    ada_player = db.scalar(select(Player).where(Player.display_name == "Ada"))
    assert f'href="/matches/new?opponent={ada_player.id}"' in bob.get("/play").text
    assert f'href="/matches/new?opponent={ada_player.id}"' in bob.get("/").text
    bob.post(f"/play/{ada_id}/in")
    bob_player = db.scalar(select(Player).where(Player.display_name == "Bob"))
    assert f'href="/matches/new?opponent={bob_player.id}"' in client.get("/play").text  # Ada, per responder
    assert "Record with Bob" in client.get("/play").text


def test_post_card_shows_contact_escaped(client, db, ada):
    player = db.scalar(select(Player).where(Player.display_name == "Ada"))
    player.contact = "<b>Office</b> 2.14"
    db.commit()
    page = client.get("/play").text
    assert "&lt;b&gt;Office&lt;/b&gt; 2.14" in page and "<b>Office</b>" not in page


def test_home_strip_shows_three_posts_and_empty_line(client, db):
    login(client, "Ada")
    assert "Nobody is up for a game yet today." in client.get("/").text
    for name in ("Ada", "Bob", "Cy", "Di"):
        other = browser(client, name)
        other.post("/play", data={"when": "now", "note": f"note of {name}"})
    login(client, "Ada")
    html = client.get("/").text
    assert html.count('class="card post') == 3
    assert html.index("note of Ada") < html.index("note of Bob")  # your own first
    assert html.count('name="back" value="home"') == 2  # Bob's and Cy's "I'm in"; Ada's own has no form
    assert 'href="/play"' in html


def test_nav_has_play_for_signed_in_only(client):
    assert 'href="/play"' not in client.get("/").text
    login(client, "Ada")
    html = client.get("/play").text
    assert re.search(r'<nav class="topnav".*?<a href="/play" aria-current="page">Play</a>', html, re.S)
    assert html.count('aria-current="page"') == 1  # the tab bar has no Play place
    assert '<a href="/play">Play</a>' in client.get("/").text


def test_board_links_use_root_path(tmp_path):
    rooted = Settings(
        _env_file=None, debug=True, base_url="http://testserver/pingpong", admin_name="", admin_password="",
        database_url=f"sqlite:///{tmp_path / 'root.db'}",
    )  # fmt: skip
    app = create_app(rooted)
    Base.metadata.create_all(app.state.engine)
    with app.state.sessionmaker() as db:
        make_player(db, "Ada", password="correct horse")
        make_player(db, "Bob", password="correct horse")
        db.commit()
    with TestClient(app, root_path="/pingpong", headers=ORIGIN) as c:
        for name in ("Ada", "Bob"):
            c.cookies.clear()
            response = c.post(
                "/pingpong/auth/login",
                data={"name": name, "password": "correct horse"},
                follow_redirects=False,
            )
            assert response.status_code == 303, response.text
            saved = c.post("/pingpong/play", data={"when": "now", "note": "hi"}, follow_redirects=False)
            assert saved.headers["location"].startswith("/pingpong/play#post-")
        with app.state.sessionmaker() as db:
            ada_post = db.scalar(select(GamePost.id).order_by(GamePost.id))
        c.post(f"/pingpong/play/{ada_post}/in")
        pages = [c.get("/pingpong/play").text, c.get("/pingpong/").text]
        for html in pages:
            assert "/pingpong/play" in html
            for attr in re.findall(r'\b(?:href|action)="(/[^"]*)"', html):
                assert attr.startswith("/pingpong/"), attr
        gone = c.post("/pingpong/play/9999/in", follow_redirects=False)
        assert gone.headers["location"] == "/pingpong/play?gone=1"


def test_post_card_shadow_is_rounded(client, ada):
    """The halftone shadow behind a post card follows the card's rounded corners, like `.rank-ds`."""
    assert 'class="ds post-ds"' in client.get("/play").text
    css = (Path(__file__).parents[2] / "app" / "static" / "css" / "app.css").read_text()
    assert re.search(r"\.post-ds \{[^}]*border-radius: 12px", css)


def test_times_hidden_only_under_now(client):
    """CSS hides the times while "Now" is checked; a refused "Later today" form comes back with "Later"
    checked, so its times and the error stay visible."""
    css = (Path(__file__).parents[2] / "app" / "static" / "css" / "app.css").read_text()
    assert ".post-form:has(#when-now:checked) :is(.post-times, .post-hint) { display: none; }" in css
    login(client, "Ada")
    html = client.post("/play", data={"when": "later", "start": "", "until": ""}).text
    assert 'id="when-later" value="later" checked' in html and 'id="when-now" value="now" checked' not in html
    assert re.search(r'<input id="start"[^>]*aria-invalid="true"', html)
