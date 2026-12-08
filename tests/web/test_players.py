"""Profile page, settings and deleting an account."""

import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Match, Player, Token
from app.services import auth, players
from app.services.ledger import rebuild
from app.timeutil import utcnow
from tests.conftest import login
from tests.factories import make_match, make_player


def rating_of(db, player_id):
    db.expire_all()
    return db.get(Player, player_id).rating


@pytest.fixture
def ada(client):
    return login(client, "Ada")


def test_profile_shows_everything(client, db, settings, ada):
    bob = make_player(db, "Bob")
    for i in range(3):
        make_match(db, ada, bob, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(days=2, hours=-i))
    rebuild(db, settings)
    db.commit()
    page = client.get(f"/players/{ada.id}")
    assert page.status_code == 200
    html = page.text
    assert "Ada" in html
    assert 'class="rating-chart"' in html and "<polyline" in html
    assert "view-transition-name: player-" + str(ada.id) in html
    assert "3–0" in html  # record
    assert "Favourite opponent" in html and "Bob" in html  # 3 wins against Bob
    assert "Head to head" in html and "First Contact" in html
    assert "Locked" in html  # awards not earned yet
    assert "@" not in html.split("<main", 1)[-1]  # no email or password on the page
    assert "/matches/" in html  # recent matches link


def test_profile_is_public_and_unknown_id_is_404(client, db):
    bob = make_player(db, "Bob")
    db.commit()
    assert client.get(f"/players/{bob.id}").status_code == 200
    assert client.get("/players/9999").status_code == 404
    assert 'href="/me"' not in client.get(f"/players/{bob.id}").text


def test_own_profile_links_to_settings(client, ada):
    assert 'href="/me"' in client.get(f"/players/{ada.id}").text


def test_chart_degenerate(app):
    env = app.state.templates.env
    template = env.from_string(
        '{% from "macros/charts.html" import rating_chart %}{{ rating_chart(points, 640, 240) }}'
    )
    empty = template.render(points=[])
    assert "No rating history yet" in empty and "<polyline" not in empty
    one = template.render(points=[1000.0])
    assert "<circle" in one and "<polyline" not in one and "nan" not in one and "inf" not in one
    flat = template.render(points=[1000.0, 1000.0, 1000.0])
    assert "<polyline" in flat and "nan" not in flat
    many = template.render(points=[1000.0, 1016.0, 1031.5, 1020.0])
    assert "<polyline" in many and "Postdoc" in many and "match 3" in many


def test_profile_of_a_fresh_player_renders(client, ada):
    page = client.get(f"/players/{ada.id}")
    assert page.status_code == 200 and "No rating history yet" in page.text
    assert "3 matches against the same player" in page.text


def test_settings_needs_sign_in(client):
    response = client.get("/me", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"].startswith("/auth/login?next=/me")
    assert client.post("/me", data={"name": "X"}, follow_redirects=False).status_code == 303


def test_settings_change_name_colour_face(client, db, ada):
    page = client.get("/me")
    assert page.status_code == 200 and 'value="Ada"' in page.text and "Signed in as <b>Ada</b>" in page.text
    response = client.post(
        "/me", data={"name": "  Ada   L ", "color": "mint", "face": "cool"}, follow_redirects=False
    )
    assert response.status_code == 303 and response.headers["location"] == "/me?saved=1"
    db.expire_all()
    me = db.get(Player, ada.id)
    assert (me.display_name, me.name_key, me.avatar_color, me.avatar_face) == (
        "Ada L",
        "ada l",
        "mint",
        "cool",
    )
    assert "Saved." in client.get("/me?saved=1").text


def test_rename_to_other_case_of_own_name(client, db, ada):
    response = client.post(
        "/me", data={"name": "ADA", "color": "sky", "face": "wink"}, follow_redirects=False
    )
    assert response.status_code == 303
    db.expire_all()
    assert db.get(Player, ada.id).display_name == "ADA"


def test_rename_conflict(client, db, ada):
    make_player(db, "Bob")
    db.commit()
    response = client.post("/me", data={"name": "BOB", "color": "mint", "face": "cool"})
    assert response.status_code == 422 and "That name is taken" in response.text
    assert 'value="BOB"' in response.text
    db.expire_all()
    me = db.get(Player, ada.id)
    assert (me.display_name, me.avatar_color) == ("Ada", "orange")


@pytest.mark.parametrize(
    "data",
    [
        {"name": "A", "color": "mint", "face": "cool"},
        {"name": "x" * 25, "color": "mint", "face": "cool"},
        {"name": "Fine", "color": "chartreuse", "face": "cool"},
        {"name": "Fine", "color": "mint", "face": "grumpy"},
        {"name": "former player", "color": "mint", "face": "cool"},
    ],
)
def test_settings_refuses_bad_input(client, db, ada, data):
    assert client.post("/me", data=data).status_code == 422
    db.expire_all()
    assert db.get(Player, ada.id).display_name == "Ada"


def test_delete_account_anonymises_and_signs_out(client, db, settings, ada):
    bob = make_player(db, "Bob")
    for i in range(5):
        make_match(db, ada, bob, played_at=utcnow() - timedelta(days=2, hours=-i))
    rebuild(db, settings)
    db.commit()
    before = rating_of(db, bob.id)
    response = client.post("/me/delete", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    db.expire_all()
    gone = db.get(Player, ada.id)
    assert gone.deleted_at is not None
    assert gone.display_name == "Former player" and gone.name_key == f"former-{ada.id}"
    assert db.scalar(select(Match).where(Match.reporter_id == ada.id)) is not None  # matches stay
    assert rating_of(db, bob.id) == before
    # Signed out: the old cookie is ignored.
    assert client.get("/me", follow_redirects=False).status_code == 303


def test_delete_removes_password_and_tokens(client, db, ada):
    bob = make_player(db, "Bob")
    db.get(Player, ada.id).is_admin = True
    db.add_all(
        [
            Token(kind="invite", token_hash="a" * 64, created_by_id=ada.id),
            Token(kind="invite", token_hash="b" * 64, created_by_id=ada.id, used_at=utcnow()),
            Token(kind="reset", token_hash="c" * 64, player_id=ada.id, created_by_id=bob.id),
        ]
    )
    db.commit()
    client.post("/me/delete")
    db.expire_all()
    gone = db.get(Player, ada.id)
    assert gone.password_hash is None and not gone.is_admin
    left = db.scalars(select(Token).where(Token.kind != "poster")).all()
    assert [t.token_hash for t in left] == ["b" * 64]  # unused invites and reset links are gone


def test_deleted_profile_shows_former_player(client, db, settings):
    ada = login(client, "Ada")
    bob = make_player(db, "Bob")
    make_match(db, ada, bob, games=[(11, 3), (11, 4)], played_at=utcnow() - timedelta(days=1))
    rebuild(db, settings)
    db.commit()
    client.post("/me/delete")
    page = client.get(f"/players/{ada.id}")
    assert page.status_code == 200
    assert "Former player" in page.text and "Ada" not in page.text
    assert "Bob" in page.text  # the match with its opponent
    assert 'href="/me"' not in page.text
    # The other player's profile shows the former player as the opponent.
    other = client.get(f"/players/{bob.id}")
    assert "Former player" in other.text and "Ada" not in other.text


def test_delete_two_accounts(client, db):
    first = login(client, "Ada")
    assert client.post("/me/delete", follow_redirects=False).status_code == 303
    second = login(client, "Cy")
    assert client.post("/me/delete", follow_redirects=False).status_code == 303
    db.expire_all()
    keys = {db.get(Player, first.id).name_key, db.get(Player, second.id).name_key}
    assert keys == {f"former-{first.id}", f"former-{second.id}"}
    # The freed name can be taken again.
    assert login(client, "Ada").display_name == "Ada"


def test_delete_needs_post_from_this_site(client, ada):
    assert client.post("/me/delete", headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.get("/me/delete").status_code == 405


def test_invite_shows_qr_and_link(client, db, ada):
    page = client.post("/me/invite")
    assert page.status_code == 200
    assert "<svg" in page.text and "Works once, until" in page.text and 'data-copy="invite-link"' in page.text
    link = re.search(r'value="(http://testserver/join\?t=[^"]+)"', page.text).group(1)
    token = db.scalar(select(Token).where(Token.kind == "invite"))
    assert token.created_by_id == ada.id and token.plain is None
    assert 'action="/me/invite"' in page.text  # the "New code" button
    assert token.token_hash != link.split("t=")[1]


def test_invite_needs_post(client, ada, db):
    assert client.get("/me/invite").status_code == 405
    assert db.scalar(select(Token.id).where(Token.kind == "invite")) is None


def test_invite_needs_sign_in(client, db):
    assert client.post("/me/invite", follow_redirects=False).status_code == 303
    assert db.scalar(select(Token.id).where(Token.kind == "invite")) is None


def test_invited_player_has_invited_by(client, db, ada):
    page = client.post("/me/invite")
    path = re.search(r'value="http://testserver(/join\?t=[^"]+)"', page.text).group(1)
    newcomer = TestClient(client.app, headers={"Origin": "http://testserver"})
    assert newcomer.get(path, follow_redirects=False).status_code == 303
    data = {"name": "Bea", "color": "sky", "face": "cool", "password": "correct horse"}
    response = newcomer.post("/auth/welcome", data={**data, "password2": "correct horse"})
    assert response.status_code == 200 and response.url.path == "/"
    assert db.scalar(select(Player.invited_by_id).where(Player.name_key == "bea")) == ada.id


def test_settings_page_offers_invite_and_password(client, ada):
    page = client.get("/me").text
    assert 'action="/me/invite"' in page and 'action="/me/password"' in page


def test_change_password(client, db, ada):
    response = client.post(
        "/me/password",
        data={"current": "correct horse", "password": "a new password", "password2": "a new password"},
        follow_redirects=False,
    )
    assert response.status_code == 303 and response.headers["location"] == "/me?saved=password"
    assert "Password changed" in client.get("/me?saved=password").text
    assert login(client, "Ada", password="a new password").id == ada.id


def test_change_password_wrong_current(client, db, ada):
    response = client.post(
        "/me/password",
        data={"current": "not it", "password": "a new password", "password2": "a new password"},
    )
    assert response.status_code == 422 and "current password is wrong" in response.text
    assert login(client, "Ada").id == ada.id  # the old password still works


def test_change_password_limits_wrong_guesses(client, db, ada):
    wrong = {"current": "not it", "password": "a new password", "password2": "a new password"}
    for _ in range(auth.FAILS_PER_NAME):
        assert client.post("/me/password", data=wrong).status_code == 422
    right = {**wrong, "current": "correct horse"}
    response = client.post("/me/password", data=right)
    assert response.status_code == 429 and "Too many tries" in response.text
    assert login(client, "Ada").id == ada.id  # unchanged; sign-in has its own limit


def test_change_password_limit_counts_only_wrong_current(client, ada):
    for _ in range(auth.FAILS_PER_NAME + 1):
        data = {"current": "correct horse", "password": "a new password", "password2": "different one"}
        assert client.post("/me/password", data=data).status_code == 422


@pytest.mark.parametrize(
    ("password", "password2", "text"),
    [("a new password", "different one", "match"), ("short", "short", "8 to 256")],
)
def test_change_password_refused_new(client, ada, password, password2, text):
    response = client.post(
        "/me/password", data={"current": "correct horse", "password": password, "password2": password2}
    )
    assert response.status_code == 422 and text in response.text
    assert login(client, "Ada").id == ada.id


def flagged(html: str) -> dict[str, str]:
    """For each input with `aria-invalid="true"`, its name and `aria-describedby`."""
    return {
        re.search(r'name="(\w+)"', tag).group(1): re.search(r'aria-describedby="([^"]*)"', tag).group(1)
        for tag in re.findall(r"<input [^>]*>", html)
        if 'aria-invalid="true"' in tag
    }


def error_in_field(html: str, field: str, error_id: str) -> bool:
    """Whether the error paragraph sits in the `.field` block of the input named `field`."""
    block = re.search(rf'<div class="field">(?:(?!</div>).)*name="{field}".*?</div>', html, re.S)
    return block is not None and f'id="{error_id}"' in block.group()


@pytest.mark.parametrize(
    ("data", "field", "described"),
    [
        (
            {"current": "not it", "password": "a new password", "password2": "a new password"},
            "current",
            "password-error",
        ),
        (
            {"current": "correct horse", "password": "short", "password2": "short"},
            "password",
            "new-password-hint password-error",
        ),
        (
            {"current": "correct horse", "password": "a new password", "password2": "different one"},
            "password2",
            "password-error",
        ),
    ],
)
def test_change_password_error_on_its_field(client, ada, data, field, described):
    response = client.post("/me/password", data=data)
    assert response.status_code == 422
    assert flagged(response.text) == {field: described}
    assert response.text.count('id="password-error"') == 1
    assert error_in_field(response.text, field, "password-error")


def test_change_password_limit_error_marks_no_field(client, ada):
    wrong = {"current": "not it", "password": "a new password", "password2": "a new password"}
    for _ in range(auth.FAILS_PER_NAME):
        client.post("/me/password", data=wrong)
    response = client.post("/me/password", data=wrong)
    assert response.status_code == 429 and 'id="password-error"' in response.text
    assert flagged(response.text) == {}


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ({"name": "A", "color": "mint", "face": "cool"}, "name"),
        ({"name": "former player", "color": "mint", "face": "cool"}, "name"),
        ({"name": "Fine", "color": "chartreuse", "face": "cool"}, None),
    ],
)
def test_settings_error_on_its_field(client, ada, data, field):
    response = client.post("/me", data=data)
    assert response.status_code == 422
    assert response.text.count('id="name-error"') == 1
    if field is None:  # the avatar: no input is marked, the error sits above the button
        assert flagged(response.text) == {}
        assert re.search(r'id="name-error"[^>]*>[^<]*</p>\s*<button', response.text)
    else:
        assert flagged(response.text) == {"name": "name-hint name-error"}
        assert error_in_field(response.text, "name", "name-error")
    assert "aria-invalid" not in client.get("/me").text


def test_change_password_needs_sign_in(client):
    assert client.post("/me/password", data={}, follow_redirects=False).status_code == 303


def test_contact_saved_changed_and_cleared(client, db, ada):
    saved = client.post("/me/contact", data={"contact": " Room 4.12 "}, follow_redirects=False)
    assert saved.status_code == 303 and saved.headers["location"] == "/me?saved=contact#contact-h"
    page = client.get("/me?saved=contact")
    assert 'value="Room 4.12"' in page.text and "Saved." in page.text
    client.post("/me/contact", data={"contact": "Office 2.07"})
    db.expire_all()
    assert db.get(Player, ada.id).contact == "Office 2.07"
    client.post("/me/contact", data={"contact": ""})
    db.expire_all()
    assert db.get(Player, ada.id).contact is None


def test_contact_hidden_when_signed_out(client, db, settings, ada):
    client.post("/me/contact", data={"contact": "Room 4.12"})
    assert "How to reach me: Room 4.12" in client.get(f"/players/{ada.id}").text
    anon = TestClient(client.app, headers={"Origin": "http://testserver"})
    page = anon.get(f"/players/{ada.id}")
    assert page.status_code == 200
    assert "Room 4.12" not in page.text and "How to reach me" not in page.text
    # A deleted player's profile shows no line to a signed-in viewer, even if a value were left behind.
    db.expire_all()
    row = db.get(Player, ada.id)
    players.delete_account(db, settings, row)
    row.contact = "Room 4.12"
    db.commit()
    login(client, "Bob")
    page = client.get(f"/players/{ada.id}")
    assert "Former player" in page.text and "Room 4.12" not in page.text


def test_contact_is_escaped_and_not_linked(client, ada):
    client.post("/me/contact", data={"contact": "<b>x</b> https://evil.example"})
    html = client.get(f"/players/{ada.id}").text
    assert "&lt;b&gt;x&lt;/b&gt; https://evil.example" in html
    assert "<b>x</b>" not in html
    assert not re.search(r'href="[^"]*evil\.example', html)
    assert not re.search(r'href="[^"]*evil\.example', client.get("/me").text)


def test_contact_form_error_on_its_field(client, db, ada):
    page = client.post("/me/contact", data={"contact": "x" * 101})
    assert page.status_code == 422
    html = page.text
    assert "At most 100 characters." in html
    assert 'id="contact-error"' in html
    assert re.search(r'id="contact"[^>]*aria-invalid="true"', html)
    assert 'id="name"' in html and not re.search(r'id="name"[^>]*aria-invalid', html)
    assert html.count('aria-invalid="true"') == 1
    db.expire_all()
    assert db.get(Player, ada.id).contact is None


def test_contact_needs_origin(client, db, ada):
    client.post("/me/contact", data={"contact": "Room 4.12"})
    bad = client.post("/me/contact", data={"contact": "Evil"}, headers={"Origin": "http://evil.example"})
    assert bad.status_code == 403
    db.expire_all()
    assert db.get(Player, ada.id).contact == "Room 4.12"
    assert client.get("/me/contact").status_code == 405


def test_contact_needs_sign_in(client):
    anon = TestClient(client.app, headers={"Origin": "http://testserver"})
    assert anon.post("/me/contact", data={"contact": "x"}, follow_redirects=False).status_code in (303, 307)
