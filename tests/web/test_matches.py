"""Record a match, the preview, match detail and list, dispute and withdraw, and the emails."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Match, Player
from app.timeutil import utcnow
from tests.conftest import login
from tests.factories import make_match, make_player

ADA = "ada@uni-heidelberg.de"
BOB = "bob@uni-heidelberg.de"
ADMIN = "root@uni-heidelberg.de"

THREE_ONE = {
    "g1_me": "11", "g1_opp": "9",
    "g2_me": "8", "g2_opp": "11",
    "g3_me": "11", "g3_opp": "7",
    "g4_me": "11", "g4_opp": "6",
}  # fmt: skip


def entry(opponent, best_of=5, **fields):
    """Form data for the record form."""
    return {"opponent": str(opponent.id), "best_of": str(best_of), **fields}


@pytest.fixture
def players(client, db):
    """Ada (signed in on `client`) and Bob, who exists in the database."""
    ada = login(client, ADA, "Ada")
    bob = make_player(db, "Bob")
    db.commit()
    return ada, bob


def second_client(client, email, name):
    """Another browser, signed in as `email`."""
    other = TestClient(client.app, headers={"Origin": "http://testserver"})
    login(other, email, name)
    return other


def record(client, bob, **fields):
    response = client.post("/matches", data=entry(bob, **{**THREE_ONE, **fields}), follow_redirects=False)
    assert response.status_code == 303, response.text
    return response


def only_match(db):
    db.expire_all()
    return db.scalars(select(Match)).one()


def test_record_form_renders(client, players):
    html = client.get("/matches/new").text
    assert 'name="opponent"' in html and "Bob" in html
    assert html.count('name="best_of"') == 3
    assert 'name="g5_me"' in html and 'type="datetime-local"' in html
    assert 'hx-post="/matches/preview"' in html and 'hx-get="/matches/opponents"' in html
    assert "delay:250ms" in html


def test_record_form_needs_login(client):
    response = client.get("/matches/new", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/auth/login?next=/matches/new"


def test_record_plain_post(client, db, players):
    ada, bob = players
    response = record(client, bob)
    match = only_match(db)
    assert response.headers["location"] == f"/matches/{match.id}?new=1"
    assert (match.reporter_id, match.opponent_id) == (ada.id, bob.id)
    assert (match.reporter_games, match.opponent_games, match.detailed) == (3, 1, True)
    assert [(g.reporter_points, g.opponent_points) for g in match.games] == [
        (11, 9),
        (8, 11),
        (11, 7),
        (11, 6),
    ]
    ada = db.get(Player, ada.id)
    assert ada.rating > 1000 and ada.matches_played == 1


def test_record_quick(client, db, players):
    _, bob = players
    data = entry(bob, 3, quick="on", quick_me="2", quick_opp="0")
    assert client.post("/matches", data=data, follow_redirects=False).status_code == 303
    match = only_match(db)
    assert (match.reporter_games, match.opponent_games, match.detailed) == (2, 0, False)


def test_record_back_dated(client, db, players):
    _, bob = players
    when = (utcnow() - timedelta(days=2)).isoformat(timespec="minutes")
    record(client, bob, played_at=when)
    assert only_match(db).played_at < utcnow() - timedelta(days=1)


def test_record_too_old_shows_form_again(client, db, players):
    _, bob = players
    when = (utcnow() - timedelta(days=9)).isoformat(timespec="minutes")
    response = client.post("/matches", data=entry(bob, **THREE_ONE, played_at=when))
    assert response.status_code == 422
    assert "up to 7 days" in response.text and 'value="11"' in response.text
    assert f'value="{bob.id}"' in response.text and "checked" in response.text
    assert db.scalars(select(Match)).first() is None


def test_record_requires_login(client, db):
    bob = make_player(db, "Bob")
    db.commit()
    response = client.post("/matches", data=entry(bob, **THREE_ONE), follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/auth/login")
    assert db.scalars(select(Match)).first() is None


def test_reject_extra_game(client, db, players):
    _, bob = players
    data = entry(bob, 3, g1_me="11", g1_opp="5", g2_me="11", g2_opp="5", g3_me="11", g3_opp="5")
    response = client.post("/matches", data=data)
    assert response.status_code == 422
    assert "Game 3 was played after the match was decided" in response.text
    assert db.scalars(select(Match)).first() is None


def test_reject_invalid_scores(client, db, players):
    _, bob = players
    for fields in ({"g1_me": "11", "g1_opp": "10"}, {"g1_me": "ten", "g1_opp": "5"}, {"g1_me": "11"}, {}):
        response = client.post("/matches", data=entry(bob, 1, **fields))
        assert response.status_code == 422, fields
        assert 'role="alert"' in response.text
    assert db.scalars(select(Match)).first() is None


def test_reject_no_or_unknown_opponent(client, db, players):
    for data in (
        {"best_of": "1", "g1_me": "11", "g1_opp": "5"},
        {"opponent": "999", "best_of": "1", "g1_me": "11", "g1_opp": "5"},
    ):
        assert client.post("/matches", data=data).status_code == 422
    assert db.scalars(select(Match)).first() is None


def test_cannot_play_yourself(client, db, players):
    ada, _ = players
    assert client.post("/matches", data=entry(ada, **THREE_ONE)).status_code == 422


def test_preview_full(client, players):
    _, bob = players
    html = client.post("/matches/preview", data=entry(bob, **THREE_ONE)).text
    assert "Match decided: you win 3–1" in html
    assert "1000" in html and "data-countup" in html
    assert "stays Bachelor Student" in html or "Promoted to" in html or "stays" in html


def test_preview_opponent_wins(client, players):
    _, bob = players
    data = entry(bob, 1, g1_me="5", g1_opp="11")
    assert "Match decided: Bob wins 1–0" in client.post("/matches/preview", data=data).text


def test_preview_quick(client, players):
    _, bob = players
    data = entry(bob, 3, quick="on", quick_me="2", quick_opp="1")
    assert "Match decided: you win 2–1" in client.post("/matches/preview", data=data).text


def test_preview_incomplete(client, players):
    _, bob = players
    for data in (
        entry(bob, g1_me="11"),  # half a game
        entry(bob),  # nothing entered
        entry(bob, g1_me="11", g1_opp="5", g3_me="11", g3_opp="2"),  # a gap
        entry(bob, quick="on", quick_me="3"),
        {"best_of": "5"},  # no opponent
        {"opponent": "abc", "best_of": "x"},
    ):
        response = client.post("/matches/preview", data=data)
        assert response.status_code == 200, data
        assert "Match decided" not in response.text
        assert "decided is-hint" in response.text, data


def test_preview_shows_domain_message(client, players):
    _, bob = players
    html = client.post("/matches/preview", data=entry(bob, 1, g1_me="11", g1_opp="10")).text
    assert "decided is-error" in html and "win by 2" in html
    html = client.post("/matches/preview", data=entry(bob, 1, g1_me="x", g1_opp="10")).text
    assert "decided is-error" in html


def test_preview_reports_promotion(client, db, players):
    ada, bob = players
    db.get(Player, ada.id).rating = 1245.0
    db.get(Player, bob.id).rating = 1250.0
    db.commit()
    html = client.post("/matches/preview", data=entry(bob, 1, g1_me="11", g1_opp="5")).text
    assert "Promoted to Professor" in html
    assert "stays Professor" in html or "Drops to" in html


def test_preview_requires_login(client, db):
    bob = make_player(db, "Bob")
    db.commit()
    response = client.post("/matches/preview", data=entry(bob), headers={"HX-Request": "true"})
    assert response.status_code == 401 and "HX-Redirect" in response.headers


def test_opponent_search(client, db, players):
    make_player(db, "Bobby Tables")
    make_player(db, "Cleo")
    db.commit()
    html = client.get("/matches/opponents", params={"q": "bob"}).text
    assert "Bob" in html and "Bobby Tables" in html and "Cleo" not in html and "Ada" not in html
    assert "Nobody called" in client.get("/matches/opponents", params={"q": "zzz"}).text


def test_opponent_search_keeps_selected(client, db, players):
    cleo = make_player(db, "Cleo")
    db.commit()
    html = client.get("/matches/opponents", params={"q": "bob", "opponent": cleo.id}).text
    assert html.index("Cleo") < html.index("Bob") and f'value="{cleo.id}" checked' in html


def test_recent_opponents_come_first(client, db, players):
    ada, _ = players
    cleo = make_player(db, "Cleo")
    zed = make_player(db, "Zed")
    zed.rating = 1300.0  # best rated, but never played
    make_match(db, ada, cleo)
    db.commit()
    html = client.get("/matches/new").text
    assert html.index("Cleo") < html.index("Zed")


def test_deleted_opponent_hidden(client, db, players):
    _, bob = players
    row = db.get(Player, bob.id)
    row.deleted_at = utcnow()
    row.display_name = "Former player"
    db.commit()
    assert "Former player" not in client.get("/matches/new").text
    assert "Former player" not in client.get("/matches/opponents", params={"q": "former"}).text
    assert client.get("/matches/new", params={"opponent": bob.id}).text.count('name="opponent"') == 0
    response = client.post("/matches", data=entry(bob, **THREE_ONE))
    assert response.status_code == 422 and "exist" in response.text
    assert db.scalars(select(Match)).first() is None


def test_opponent_email_with_link(client, db, players, mailer):
    _, bob = players
    record(client, bob)
    match = only_match(db)
    assert len(mailer.sent) == 2  # Ada's sign-in link, then Bob's notice
    notice = mailer.sent[-1]
    assert notice.to == BOB and "Ada" in notice.subject
    assert "you lost 1–3" in notice.body and "11–9" not in notice.body.split("(")[0]
    assert f"http://testserver/matches/{match.id}" in notice.body
    assert "dispute" in notice.body and "48 hours" in notice.body


def test_no_email_for_account_without_address(client, db, players, mailer):
    _, bob = players
    row = db.get(Player, bob.id)
    row.email = None
    db.commit()
    record(client, bob)
    assert len(mailer.sent) == 1  # only the sign-in link


def test_detail_shows_rating_changes_and_burst_once(client, db, players):
    _, bob = players
    record(client, bob)
    match = only_match(db)
    page = client.get(f"/matches/{match.id}?new=1").text
    assert "Ada beat Bob" in page and "3–1" in page
    assert "11" in page and "data-countup" in page and "Rating change" in page
    assert "data-burst" in page
    assert "data-burst" not in client.get(f"/matches/{match.id}").text
    assert "G4" in page and 'class="empty"' not in page.split("Games")[1].split("Rating change")[0]


def test_detail_is_public_and_404(client, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, quick=(2, 1))
    db.commit()
    page = client.get(f"/matches/{match.id}").text
    assert "Entered as games won only" in page
    assert "Sign in" in page  # the matches is young: an invitation to sign in to dispute
    assert client.get("/matches/999").status_code == 404


def test_withdraw_and_dispute_buttons(client, db, players):
    _, bob = players
    record(client, bob)
    match = only_match(db)
    page = client.get(f"/matches/{match.id}").text
    assert "withdraw-dialog" in page and "dispute-dialog" not in page  # Ada is the reporter
    assert 'data-confirm="withdraw-dialog" hidden>' in page  # shown by app.js; <noscript> form otherwise
    bob_client = second_client(client, BOB, "Bobby")
    page = bob_client.get(f"/matches/{match.id}").text
    assert "dispute-dialog" in page and "withdraw-dialog" not in page
    assert 'data-confirm="dispute-dialog" hidden>' in page


def test_withdraw(client, db, players):
    ada, bob = players
    record(client, bob)
    match = only_match(db)
    response = client.post(f"/matches/{match.id}/withdraw", follow_redirects=False)
    assert response.status_code == 303
    assert only_match(db).status == "void"
    ada = db.get(Player, ada.id)
    assert ada.rating == 1000.0 and ada.matches_played == 0
    page = client.get(f"/matches/{match.id}").text
    assert "Void" in page and "withdraw-dialog" not in page


def test_withdraw_wrong_person_or_signed_out(client, db, players):
    _, bob = players
    record(client, bob)
    match = only_match(db)
    bob_client = second_client(client, BOB, "Bobby")
    response = bob_client.post(f"/matches/{match.id}/withdraw")
    assert response.status_code == 422 and "Only the player who entered" in response.text
    anonymous = TestClient(client.app, headers={"Origin": "http://testserver"})
    assert anonymous.post(f"/matches/{match.id}/withdraw", follow_redirects=False).status_code == 303
    assert only_match(db).status == "active"


def test_dispute_emails_admins(client, db, players, mailer, settings):
    ada, bob = players
    settings.admin_emails_raw = f"{ADMIN}, other@uni-heidelberg.de"
    record(client, bob)
    match = only_match(db)
    bob_client = second_client(client, BOB, "Bobby")
    mailer.sent.clear()
    response = bob_client.post(
        f"/matches/{match.id}/dispute", data={"reason": "  Wrong score  "}, follow_redirects=False
    )
    assert response.status_code == 303
    db.expire_all()
    match = db.scalars(select(Match)).one()
    assert match.status == "disputed" and match.dispute_reason == "Wrong score"
    assert sorted(m.to for m in mailer.sent) == ["other@uni-heidelberg.de", ADMIN]
    message = mailer.sent[0]
    assert "Wrong score" in message.body and f"/matches/{match.id}" in message.body
    assert "Disputed" in message.subject
    assert db.get(Player, ada.id).matches_played == 0
    page = bob_client.get(f"/matches/{match.id}").text
    assert "Disputed" in page and "Wrong score" in page and "dispute-dialog" not in page
    assert "Wrong score" not in TestClient(client.app).get(f"/matches/{match.id}").text  # not for visitors
    admin_client = second_client(client, ADMIN, "Root")
    assert "Wrong score" in admin_client.get(f"/matches/{match.id}").text


def test_dispute_needs_a_reason(client, db, players, mailer):
    _, bob = players
    record(client, bob)
    match = only_match(db)
    bob_client = second_client(client, BOB, "Bobby")
    mailer.sent.clear()
    response = bob_client.post(f"/matches/{match.id}/dispute", data={"reason": "  "})
    assert response.status_code == 422 and "Say why you dispute" in response.text
    assert only_match(db).status == "active" and not mailer.sent


def test_actions_hidden_after_the_window(client, db, players):
    _, bob = players
    record(client, bob)
    match = only_match(db)
    match.created_at = utcnow() - timedelta(hours=49)
    db.commit()
    bob_client = second_client(client, BOB, "Bobby")
    for who in (client, bob_client):
        page = who.get(f"/matches/{match.id}").text
        assert "dialog" not in page and "Something wrong" not in page
    assert client.post(f"/matches/{match.id}/withdraw").status_code == 422
    assert bob_client.post(f"/matches/{match.id}/dispute", data={"reason": "late"}).status_code == 422
    assert only_match(db).status == "active"


def test_signed_out_visitor_sees_sign_in_hint_only_inside_the_window(client, db, players):
    _, bob = players
    record(client, bob)
    match = only_match(db)
    visitor = TestClient(client.app)
    assert "to dispute or withdraw it" in visitor.get(f"/matches/{match.id}").text
    match.created_at = utcnow() - timedelta(hours=60)
    db.commit()
    assert "to dispute or withdraw it" not in visitor.get(f"/matches/{match.id}").text


def test_match_list_pages(client, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    for i in range(35):
        make_match(db, ada, bob, quick=(2, 0), played_at=utcnow() - timedelta(hours=i + 1))
    make_match(db, bob, ada, quick=(2, 1), played_at=utcnow() - timedelta(hours=100), status="void")
    db.commit()
    first = client.get("/matches").text
    assert first.count('class="match-row"') == 30 and "Page 1 of 2" in first
    assert 'rel="next"' in first and 'rel="prev"' not in first
    second = client.get("/matches?page=2").text
    assert second.count('class="match-row"') == 6 and "void" in second and 'rel="prev"' in second
    assert client.get("/matches?page=99").text.count('class="match-row"') == 6  # clamped
    assert client.get("/matches?page=0").text.count('class="match-row"') == 30


def test_match_list_empty(client):
    assert "No matches yet" in client.get("/matches").text


def test_links_use_root_path(settings, tmp_path):
    from app.config import Settings
    from app.db import Base
    from app.main import create_app

    rooted = Settings(
        _env_file=None, debug=True, base_url="http://testserver/spin",
        database_url=f"sqlite:///{tmp_path / 'root.db'}",
    )  # fmt: skip
    app = create_app(rooted)
    Base.metadata.create_all(app.state.engine)
    with app.state.sessionmaker() as db:
        ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
        match = make_match(db, ada, bob, quick=(2, 0))
        db.commit()
        match_id = match.id
    with TestClient(app, root_path="/spin") as c:
        listing = c.get("/spin/matches").text
        assert f'href="/spin/matches/{match_id}"' in listing and 'href="/matches' not in listing
        detail = c.get(f"/spin/matches/{match_id}").text
        assert 'href="/spin/matches"' in detail and 'href="/spin/auth/login?next=/matches/' in detail
        assert 'href="/matches' not in detail
