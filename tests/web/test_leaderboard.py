"""The leaderboard page and its htmx partial."""

from datetime import datetime, timedelta

from app.services.ledger import rebuild
from app.timeutil import utcnow
from tests.conftest import login
from tests.factories import make_match, make_player


def populate(db, settings):
    """Ada and Bob have 6 matches this semester; Cy has one match, so Cy is provisional."""
    ada, bob, cy = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Cy")
    now = utcnow()
    for i in range(6):
        make_match(db, ada, bob, played_at=now - timedelta(hours=8 - i))
    make_match(db, cy, bob, played_at=now - timedelta(hours=1))
    rebuild(db, settings)
    db.commit()
    return ada, bob, cy


def test_empty_state(client):
    for url in ("/leaderboard", "/leaderboard?view=semester"):
        response = client.get(url)
        assert response.status_code == 200 and "No matches yet" in response.text


def test_ranked_and_provisional(client, db, settings):
    populate(db, settings)
    html = client.get("/leaderboard").text
    assert "Visiting researchers" in html
    ranked, visiting = html.split("Visiting researchers")
    assert "Ada" in ranked and "Bob" in ranked and "Cy" not in ranked.split("Tiers")[0]
    assert "Cy" in visiting
    assert "Nobel Laureate" in html and "Everyone starts as a PhD Student" in html


def test_semester_view(client, db, settings):
    populate(db, settings)
    html = client.get("/leaderboard?view=semester").text
    assert 'aria-current="page"' in html and "This semester" in html
    assert "Semester</th>" in html  # the change column is the semester gain
    assert "ranked by rating gained" in html


def test_semester_view_empty(client, db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    for i in range(6):
        make_match(db, ada, bob, played_at=datetime(2020, 5, 1, 10) + timedelta(hours=i))
    rebuild(db, settings)
    db.commit()
    response = client.get("/leaderboard?view=semester")
    assert response.status_code == 200 and "No matches yet this semester" in response.text


def test_unknown_view_falls_back_to_all(client, db, settings):
    populate(db, settings)
    assert "7 days</th>" in client.get("/leaderboard?view=banana").text


def test_htmx_returns_only_the_partial(client, db, settings):
    populate(db, settings)
    full = client.get("/leaderboard")
    part = client.get("/leaderboard?view=semester", headers={"HX-Request": "true"})
    assert "<html" in full.text and "<html" not in part.text
    assert 'id="board"' in part.text and 'hx-trigger="every 30s"' in part.text
    assert "Tiers" not in part.text and "Ada" in part.text
    assert "HX-Request" in part.headers["vary"]


def test_poll_does_not_replay_the_slide_in(client, db, settings):
    populate(db, settings)
    assert "row-in" in client.get("/leaderboard").text
    polled = client.get("/leaderboard?refresh=1", headers={"HX-Request": "true"})
    assert "row-in" not in polled.text


def test_segmented_control_works_without_js(client, db, settings):
    populate(db, settings)
    html = client.get("/leaderboard").text
    assert 'href="/leaderboard?view=semester"' in html and 'href="/leaderboard?view=all"' in html
    assert 'hx-push-url="true"' in html


def test_avatars_have_view_transition_names(client, db, settings):
    ada, bob, _ = populate(db, settings)
    html = client.get("/leaderboard").text
    assert f"view-transition-name:player-{ada.id}" in html and f"view-transition-name:player-{bob.id}" in html


def test_you_marker(client, db, settings):
    ada, bob, _ = populate(db, settings)
    assert "you-tag" not in client.get("/leaderboard").text
    me = login(client, "eve@uni-heidelberg.de", name="Eve")
    for i in range(5):
        make_match(db, me, bob, played_at=utcnow() - timedelta(minutes=30 - i))
    rebuild(db, settings)
    db.commit()
    assert "you-tag" in client.get("/leaderboard").text
