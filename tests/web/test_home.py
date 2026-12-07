"""The home page."""

from datetime import timedelta

from app.services.ledger import rebuild
from app.timeutil import utcnow
from tests.conftest import login
from tests.factories import make_match, make_player


def seed_matches(db, settings, n=6):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    for i in range(n):
        make_match(db, ada, bob, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(hours=n - i))
    rebuild(db, settings)
    db.commit()
    return ada, bob


def test_empty_state(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "No matches yet" in response.text
    assert "Who rules the table" in response.text
    assert "Your rank" not in response.text


def test_home_with_data(client, db, settings):
    seed_matches(db, settings)
    html = client.get("/").text
    assert "This semester so far" in html
    assert "Top of the table" in html and "Latest matches" in html and "Recently unlocked" in html
    assert "Ada" in html and "Bob" in html and "2–0" in html and "11–5 11–7" in html
    assert 'class="coin' in html


def test_rank_card_only_when_signed_in(client, db, settings):
    seed_matches(db, settings)
    assert "Your rank" not in client.get("/").text
    login(client, "carol@uni-heidelberg.de", name="Carol")
    html = client.get("/").text
    assert "Your rank" in html and "Visiting researcher" in html
    assert "5 more matches and you get a rank" in html


def test_rank_card_for_ranked_player(client, db, settings):
    ada, _ = seed_matches(db, settings, n=6)
    player = login(client, "dora@uni-heidelberg.de", name="Dora")
    for i in range(5):
        make_match(db, player, ada, played_at=utcnow() - timedelta(minutes=30 - i))
    rebuild(db, settings)
    db.commit()
    html = client.get("/").text
    assert "re ranked" in html and "Visiting researcher" not in html and "pts to promotion" in html


def test_links_use_url_for_with_root_path(settings, tmp_path):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.db import Base
    from app.main import create_app

    app = create_app(
        Settings(
            _env_file=None,
            debug=True,
            base_url="http://testserver/pp",
            root_path="/pp",
            database_url=f"sqlite:///{tmp_path / 'rp.db'}",
        )
    )
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as c:
        html = c.get("/").text
    assert 'href="/pp/leaderboard"' in html and "/pp/static/img/pingpong_parrot.gif" in html
    assert 'src="/static' not in html and 'href="/leaderboard' not in html
