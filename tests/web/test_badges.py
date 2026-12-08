"""The header badges: new matches against you, and open disputes for admins (Decision 32)."""

import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Match
from app.timeutil import utcnow
from app.web import matches as matches_web
from tests.conftest import login
from tests.factories import make_match, make_player


def browser(client, name, **options):
    """Another browser, signed in as `name` (registered through the poster link if it is new)."""
    other = TestClient(client.app, headers={"Origin": "http://testserver"})
    login(other, name, **options)
    return other


def new_matches_label(html):
    """The aria-label of the new-matches badge, or None."""
    found = re.search(r'<a class="badge-link" href="([^"]+)" aria-label="([^"]+)"', html)
    return found.groups() if found else None


def disputes_label(html):
    found = re.search(r'<a class="badge-link phone-only" href="([^"]+)" aria-label="([^"]+)"', html)
    return found.groups() if found else None


@pytest.fixture
def pair(client, db):
    """Bob signed in on `client`, and Ada, who exists in the database."""
    bob = login(client, "Bob")
    ada = make_player(db, "Ada", password="correct horse")
    db.commit()
    return ada, bob


def record(db, ada, bob, **kwargs):
    match = make_match(db, ada, bob, **kwargs)
    db.commit()
    return match


def test_badge_shows_new_match(client, db, pair):
    ada, bob = pair
    assert new_matches_label(client.get("/").text) is None
    match = record(db, ada, bob)
    href, label = new_matches_label(client.get("/").text)
    assert href == f"/matches/{match.id}" and label == "1 new match against you"
    assert '<span class="badge" aria-hidden="true">1</span>' in client.get("/leaderboard").text


def test_badge_links_to_the_oldest_and_counts(client, db, pair):
    ada, bob = pair
    first = record(db, ada, bob)
    second = record(db, ada, bob)
    href, label = new_matches_label(client.get("/").text)
    assert href == f"/matches/{first.id}" and label == "2 new matches against you"
    client.get(href)
    href, label = new_matches_label(client.get("/").text)
    assert href == f"/matches/{second.id}" and label == "1 new match against you"


def test_badge_cleared_on_open(client, db, pair):
    ada, bob = pair
    match = record(db, ada, bob)
    page = client.get(f"/matches/{match.id}")
    assert page.status_code == 200 and new_matches_label(page.text) is None  # not on the page that clears it
    assert new_matches_label(client.get("/").text) is None
    db.expire_all()
    assert db.get(Match, match.id).opponent_seen_at is not None


def test_detail_builds_match_detail_once(client, db, pair, monkeypatch):
    ada, bob = pair
    match = record(db, ada, bob)
    calls = []
    real = matches_web.queries.match_detail
    monkeypatch.setattr(
        matches_web.queries, "match_detail", lambda *args, **kw: calls.append(args) or real(*args, **kw)
    )
    assert client.get(f"/matches/{match.id}").status_code == 200  # the opponent's visit marks it seen
    assert len(calls) == 1
    db.expire_all()
    assert db.get(Match, match.id).opponent_seen_at is not None
    assert client.get("/matches/999999").status_code == 404


def test_only_opponent_marks_seen(client, db, pair):
    ada, bob = pair
    match = record(db, ada, bob)
    reporter, stranger = browser(client, "Ada"), browser(client, "Cy")
    for visitor in (reporter, stranger, TestClient(client.app)):
        assert visitor.get(f"/matches/{match.id}").status_code == 200
    db.expire_all()
    assert db.get(Match, match.id).opponent_seen_at is None
    assert new_matches_label(client.get("/").text) is not None
    # the reporter has no badge for their own match
    assert new_matches_label(reporter.get("/").text) is None


def test_badge_gone_after_48_hours(client, db, pair):
    ada, bob = pair
    match = record(db, ada, bob)
    match.created_at = utcnow() - timedelta(hours=47)
    db.commit()
    assert new_matches_label(client.get("/").text) is not None
    match.created_at = utcnow() - timedelta(hours=49)
    db.commit()
    assert new_matches_label(client.get("/").text) is None


def test_badge_gone_after_withdrawal_dispute_or_admin_decision(client, db, pair):
    ada, bob = pair
    withdrawn, disputed, decided = (record(db, ada, bob) for _ in range(3))
    withdrawn.status = "void"
    disputed.status = "disputed"
    decided.admin_decided = True
    db.commit()
    assert new_matches_label(client.get("/").text) is None


def test_admin_sees_dispute_count(client, db):
    root = login(client, "Root", admin=True)
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    db.commit()
    assert disputes_label(client.get("/").text) is None
    for _ in range(2):
        make_match(db, ada, bob, status="disputed")
    db.commit()
    home = client.get("/").text
    assert disputes_label(home) == ("/admin", "2 open disputes")
    assert '<span class="count">2</span><span class="sr-only"> open disputes</span>' in home
    assert '<span class="count">2</span><span class="sr-only"> open disputes</span>' in client.get("/me").text
    assert root.is_admin


def test_other_players_never_see_the_dispute_count(client, db, pair):
    ada, bob = pair
    record(db, ada, bob, status="disputed")
    for page in ("/", "/me"):
        html = client.get(page).text
        assert disputes_label(html) is None and 'class="count"' not in html


def test_signed_out_has_no_badge(client, db, pair):
    ada, bob = pair
    record(db, ada, bob)
    anonymous = TestClient(client.app)
    html = anonymous.get("/").text
    assert new_matches_label(html) is None and disputes_label(html) is None


def test_seen_is_stored_once(client, db, pair):
    ada, bob = pair
    match = record(db, ada, bob)
    client.get(f"/matches/{match.id}")
    db.expire_all()
    first = db.scalars(select(Match.opponent_seen_at)).one()
    client.get(f"/matches/{match.id}")
    db.expire_all()
    assert db.scalars(select(Match.opponent_seen_at)).one() == first
