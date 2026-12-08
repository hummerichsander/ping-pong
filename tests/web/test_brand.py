"""The "ITP Open" name in pages and emails, and the header wordmark."""

import re

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login
from tests.factories import make_match, make_player
from tests.web.test_base import make_client

OLD_NAME = "Spin " + "Physics"
ASSETS = ("itp-logo.svg", "wordmark-streak.svg", "wordmark-ball.svg")


@pytest.fixture
def seeded(client, db):
    """Ada (signed in on `client`), Bob, and one match between them."""
    ada = login(client, "Ada")
    bob = make_player(db, "Bob")
    match = make_match(db, ada, bob)
    db.commit()
    return ada, bob, match


def page_urls(bob, match) -> list[str]:
    return [
        "/", "/leaderboard", "/stats", "/awards", "/about", "/privacy", "/matches", "/semesters",
        "/auth/login", "/no-such-page", f"/players/{bob.id}", f"/matches/{match.id}",
    ]  # fmt: skip


def test_no_old_name_in_pages(client, seeded):
    _ada, bob, match = seeded
    urls = page_urls(bob, match) + ["/matches/new", "/me"]
    for visitor in (TestClient(client.app), client):
        for url in urls:
            response = visitor.get(url)
            if response.status_code in (302, 303, 307):
                continue  # a sign-in redirect for the signed-out visitor
            assert OLD_NAME not in response.text, url
            title = re.search(r"<title>(.*?)</title>", response.text, re.S).group(1).strip()
            assert title == "ITP Open" or title.endswith("· ITP Open"), (url, title)


def test_no_old_name_in_emails(client, mailer):
    login(client, "Ada")
    assert "ITP Open" in mailer.sent[0].subject
    for message in mailer.sent:
        assert OLD_NAME not in message.subject + message.body


def logo_link(html: str) -> str:
    return re.search(r'<a class="logo".*?</a>', html, re.S).group(0)


def test_wordmark_accessible_name(client):
    link = logo_link(client.get("/").text)
    assert len(re.findall(r'role="img"', link)) == 1
    assert len(re.findall(r'aria-label="ITP Open"', link)) == 1
    imgs = re.findall(r"<img\b[^>]*>", link)
    assert len(imgs) == 3 and all('alt=""' in img for img in imgs)
    assert "avatar" not in link and "<svg" not in link
    assert re.search(r'<span class="wm-pen"[^>]*aria-hidden="true">pen</span>', link)


def test_wordmark_root_path(tmp_path):
    client = make_client(tmp_path, root_path="/pp")
    link = logo_link(client.get("/").text)
    sources = re.findall(r'<img\b[^>]*\bsrc="([^"]+)"', link)
    assert len(sources) == 3
    for source in sources:
        assert source.startswith("/pp/static/img/"), source
        asset = client.get(source)
        assert asset.status_code == 200, source
        assert asset.headers["content-type"].startswith("image/svg+xml"), source
    assert {source.rsplit("/", 1)[1] for source in sources} == set(ASSETS)
