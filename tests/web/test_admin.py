"""The admin page: disputes, void and correct, sign-in links and merging players."""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import Base
from app.models import LoginToken, Match, Player, PlayerAward, RatingChange
from app.services import matches as matches_service
from app.timeutil import utcnow
from tests.conftest import login
from tests.factories import make_match, make_player

ADMIN = "root@uni-heidelberg.de"


@pytest.fixture
def admin(client, settings):
    settings.admin_emails_raw = ADMIN
    login(client, ADMIN, "Root")
    return client


def anonymous_client(client):
    """Another browser, not signed in."""
    return TestClient(client.app, headers={"Origin": "http://testserver"})


def rating_of(db, player_id):
    db.expire_all()
    return db.get(Player, player_id).rating


def admin_routes(app):
    """`(method, path)` of every route under /admin, with ids filled in."""
    found = []
    todo = list(app.routes)
    while todo:
        route = todo.pop()
        if hasattr(route, "original_router"):  # an included router (FastAPI wraps it lazily)
            todo.extend(route.original_router.routes)
        elif isinstance(route, APIRoute) and route.path.startswith("/admin"):
            path = route.path.replace("{match_id}", "1")
            found += [(method, path) for method in sorted(route.methods - {"HEAD", "OPTIONS"})]
    return sorted(found)


def test_admin_routes_exist(app):
    assert len(admin_routes(app)) == 6


def test_admin_routes_hidden(app, client, settings):
    settings.admin_emails_raw = ADMIN
    routes = admin_routes(app)
    for method, path in routes:  # signed out
        assert client.request(method, path, data={}).status_code == 404, (method, path)
    login(client, "ada@uni-heidelberg.de", "Ada")  # signed in, not an admin
    for method, path in routes:
        assert client.request(method, path, data={}).status_code == 404, (method, path)


def test_admin_page_lists_disputes_with_reasons(admin, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, games=[(11, 5), (11, 7)])
    db.commit()
    matches_service.dispute(db, admin.app.state.settings, match, bob, "Score was 11-9")
    page = admin.get("/admin")
    assert page.status_code == 200
    assert "Disputed matches" in page.text and "Score was 11-9" in page.text
    assert f"/admin/matches/{match.id}/edit" in page.text


def test_admin_page_ids_are_unique(admin, db):
    """A disputed match is listed twice (disputes and all matches); its confirm dialogs must not share ids."""
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, games=[(11, 5), (11, 7)])
    db.commit()
    matches_service.dispute(db, admin.app.state.settings, match, bob, "Score was 11-9")
    ids = re.findall(r'\bid="([^"]+)"', admin.get("/admin").text)
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)


def test_reinstate_disputed_and_void(admin, db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, games=[(11, 5), (11, 7)])
    db.commit()
    matches_service.dispute(db, settings, match, bob, "Wrong")
    assert rating_of(db, ada.id) == 1000
    response = admin.post(
        f"/admin/matches/{match.id}/status", data={"status": "active"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert rating_of(db, ada.id) > 1000
    db.refresh(match)
    assert match.status == "active"
    admin.post(f"/admin/matches/{match.id}/status", data={"status": "void"})
    assert rating_of(db, ada.id) == 1000 and rating_of(db, bob.id) == 1000
    db.refresh(match)
    assert match.status == "void"


def test_status_refusals(admin, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    active = make_match(db, ada, bob)
    void = make_match(db, ada, bob, status="void")
    db.commit()
    response = admin.post(f"/admin/matches/{active.id}/status", data={"status": "active"})
    assert response.status_code == 422 and "disputed" in response.text
    assert admin.post(f"/admin/matches/{void.id}/status", data={"status": "void"}).status_code == 422
    assert admin.post(f"/admin/matches/{active.id}/status", data={"status": "bogus"}).status_code == 422
    assert admin.post("/admin/matches/999/status", data={"status": "void"}).status_code == 404


def test_edit_form_shows_current_values(admin, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    detailed = make_match(db, ada, bob, games=[(11, 5), (7, 11), (11, 9)])
    quick = make_match(db, ada, bob, quick=(2, 1))
    db.commit()
    html = admin.get(f"/admin/matches/{detailed.id}/edit").text
    assert 'name="g2_me" value="7"' in html and 'name="g2_opp" value="11"' in html
    assert admin.get(f"/admin/matches/{quick.id}/edit").text.count("checked") >= 2  # format and quick toggle


def test_correct_changes_scores_and_ratings(admin, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, games=[(11, 5), (11, 7)])
    db.commit()
    admin.post(f"/admin/matches/{match.id}/status", data={"status": "void"})  # a void match can be corrected
    data = {"best_of": "3", "g1_me": "5", "g1_opp": "11", "g2_me": "7", "g2_opp": "11"}
    response = admin.post(f"/admin/matches/{match.id}/edit", data=data, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == f"/matches/{match.id}"
    db.expire_all()
    match = db.get(Match, match.id)
    assert (match.reporter_games, match.opponent_games) == (0, 2)
    assert [(g.reporter_points, g.opponent_points) for g in match.games] == [(5, 11), (7, 11)]
    assert match.status == "void"  # a correction keeps the status
    assert match.status_changed_by_id is not None and matches_service.decided_by_admin(match)


def test_correct_recalculates_ratings(admin, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, games=[(11, 5), (11, 7)])
    db.commit()
    data = {"best_of": "3", "quick": "on", "quick_me": "1", "quick_opp": "2"}
    admin.post(f"/admin/matches/{match.id}/edit", data=data)
    db.expire_all()
    assert db.get(Player, bob.id).rating > 1000 > db.get(Player, ada.id).rating
    assert db.get(Match, match.id).games == []  # a quick entry has no game rows


def test_correct_date_and_keeps_it_when_unchanged(admin, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(days=30))
    db.commit()
    original = match.played_at
    page = admin.get(f"/admin/matches/{match.id}/edit").text
    played = re.search(r'name="played_at" type="datetime-local" value="([^"]+)"', page).group(1)
    data = {"best_of": "3", "g1_me": "11", "g1_opp": "3", "g2_me": "11", "g2_opp": "7", "played_at": played}
    assert (
        admin.post(f"/admin/matches/{match.id}/edit", data=data).status_code == 200
    )  # redirected to the page
    db.expire_all()
    assert db.get(Match, match.id).played_at == original  # 30 days back is allowed and stays
    data["played_at"] = "2020-01-02T10:00"
    admin.post(f"/admin/matches/{match.id}/edit", data=data)
    db.expire_all()
    assert db.get(Match, match.id).played_at.year == 2020


def test_correct_invalid(admin, db):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    match = make_match(db, ada, bob, games=[(11, 5), (11, 7)])
    db.commit()
    before = (rating_of(db, ada.id), rating_of(db, bob.id))
    bad = [
        {"best_of": "3", "g1_me": "11", "g1_opp": "10", "g2_me": "11", "g2_opp": "7"},  # 11-10 isn't a game
        {"best_of": "3", "g1_me": "11", "g1_opp": "5"},  # undecided
        {"best_of": "3", "quick": "on", "quick_me": "3", "quick_opp": "0"},  # too many games for best of 3
        {
            "best_of": "3",
            "g1_me": "11",
            "g1_opp": "5",
            "g2_me": "11",
            "g2_opp": "7",
            "played_at": "2999-01-01T10:00",
        },
        {"best_of": "3", "g1_me": "11", "g1_opp": "5", "g2_me": "11", "g2_opp": "7", "played_at": "nonsense"},
    ]
    for data in bad:
        response = admin.post(f"/admin/matches/{match.id}/edit", data=data)
        assert response.status_code == 422, data
        assert 'role="alert"' in response.text
    db.expire_all()
    stored = db.get(Match, match.id)
    assert [(g.reporter_points, g.opponent_points) for g in stored.games] == [(11, 5), (11, 7)]
    assert stored.status_changed_at is None and stored.best_of == 3
    assert (rating_of(db, ada.id), rating_of(db, bob.id)) == before


def test_admin_link_works_and_is_shown_once(admin, db):
    page = admin.post("/admin/links", data={"email": "  New.Person@uni-heidelberg.de "})
    assert page.status_code == 200
    link = re.search(r'value="(http://testserver/auth/confirm\?token=[^"]+)"', page.text).group(1)
    assert "new.person@uni-heidelberg.de" in page.text and "data-copy" in page.text
    assert "not in ALLOWED_EMAIL_DOMAINS" not in page.text
    assert link.split("token=")[1] not in admin.get("/admin").text  # gone on the next visit
    token = db.scalar(select(LoginToken).where(LoginToken.email == "new.person@uni-heidelberg.de"))
    assert token.created_by_id is not None
    assert timedelta(days=6, hours=23) < token.expires_at - utcnow() <= timedelta(days=7)
    fresh = anonymous_client(admin)
    confirm = fresh.get(link.removeprefix("http://testserver"))
    assert confirm.status_code == 200


def test_admin_link_any_domain(admin, db):
    page = admin.post("/admin/links", data={"email": "visitor@example.org"})
    assert page.status_code == 200
    assert "not in ALLOWED_EMAIL_DOMAINS" in page.text
    assert db.scalar(select(LoginToken).where(LoginToken.email == "visitor@example.org")) is not None
    link = re.search(r'value="http://testserver(/auth/confirm\?token=[^"]+)"', page.text).group(1)
    token = link.split("token=")[1]
    fresh = anonymous_client(admin)
    assert fresh.get(link).status_code == 200
    response = fresh.post("/auth/confirm", data={"token": token}, follow_redirects=False)
    assert response.status_code == 303  # on to onboarding


def test_admin_link_in_nav(admin, client):
    html = admin.get("/").text
    assert re.search(r'<nav class="topnav".*?<a href="/admin">Admin</a>', html, re.S)
    assert 'href="/admin"' in admin.get("/me").text  # the settings page, for the phone layout
    visitor = anonymous_client(admin)
    assert 'href="/admin"' not in visitor.get("/").text
    login(visitor, "bob@uni-heidelberg.de", "Bob")
    assert 'href="/admin"' not in visitor.get("/").text
    assert 'href="/admin"' not in visitor.get("/me").text


def test_merge_confirm_validates_before_the_dialog(admin):
    html = admin.get("/admin").text
    button = re.search(r'<button[^>]*data-confirm="merge-dialog"[^>]*>', html).group()
    assert "data-validate" in button
    assert html.count("required") >= 2  # both selects stay required
    js = (Path(__file__).parents[2] / "app" / "static" / "js" / "app.js").read_text()
    assert "reportValidity" in js and "data-validate" in js
    assert (
        admin.post("/admin/merge", data={"keep": "", "remove": ""}).status_code == 422
    )  # no JS: server says so


def test_admin_link_invalid_email(admin, db):
    response = admin.post("/admin/links", data={"email": "not an email"})
    assert response.status_code == 422 and "email address" in response.text
    assert db.scalar(select(LoginToken).where(LoginToken.created_by_id.is_not(None))) is None


def test_merge_moves_matches_and_rebuilds(admin, db, settings):
    keep, dup, carl = (
        make_player(db, "Keep"),
        make_player(db, "Dup", "dup@uni-heidelberg.de"),
        make_player(db, "Carl"),
    )
    make_match(db, dup, carl, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(hours=3))
    make_match(db, carl, keep, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(hours=2))
    db.commit()
    page = admin.post("/admin/merge", data={"keep": keep.id, "remove": dup.id})
    assert page.status_code == 200 and "Merged Dup into Keep" in page.text
    db.expire_all()
    removed = db.get(Player, dup.id)
    assert removed.is_deleted and removed.email is None and removed.display_name == "Former player"
    assert removed.matches_played == 0 and removed.rating == 1000
    kept = db.get(Player, keep.id)
    assert kept.matches_played == 2 and (kept.wins, kept.losses) == (1, 1)
    assert db.scalar(select(Player.id).where(Player.id == keep.id, Player.email.is_not(None))) == keep.id


def test_merge_refused(admin, db):
    ada, bob, carl = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Carl")
    make_match(db, ada, bob)
    db.commit()
    response = admin.post("/admin/merge", data={"keep": ada.id, "remove": bob.id})
    assert response.status_code == 422 and "played each other" in response.text
    db.expire_all()
    assert not db.get(Player, bob.id).is_deleted and db.get(Player, bob.id).email is not None
    assert admin.post("/admin/merge", data={"keep": ada.id, "remove": ada.id}).status_code == 422
    assert admin.post("/admin/merge", data={"keep": ada.id}).status_code == 422
    assert admin.post("/admin/merge", data={"keep": ada.id, "remove": 999}).status_code == 422
    admin.post("/admin/merge", data={"keep": ada.id, "remove": carl.id})  # fine, carl hasn't played ada
    assert (
        admin.post("/admin/merge", data={"keep": ada.id, "remove": carl.id}).status_code == 422
    )  # deleted now


def test_merge_moves_every_reference(admin, db, settings):
    """No row in any table may point at the removed player afterwards (found from the metadata, so a column
    added later is covered). `status_changed_by_id` matters: a dispute left on `dup` would read as an
    admin's decision."""
    keep, dup, carl = (
        make_player(db, "Keep"),
        make_player(db, "Dup", "dup@uni-heidelberg.de"),
        make_player(db, "Carl"),
    )
    disputed = make_match(db, carl, dup, games=[(11, 5), (11, 7)])
    withdrawn = make_match(db, dup, carl, games=[(11, 5), (11, 7)])
    counted = make_match(db, dup, carl, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(days=1))
    db.commit()
    matches_service.dispute(db, settings, disputed, dup, "Wrong score")
    matches_service.withdraw(db, settings, withdrawn, dup)
    admin.post("/admin/links", data={"email": "someone@uni-heidelberg.de"})
    db.execute(LoginToken.__table__.update().values(created_by_id=dup.id))
    db.commit()
    assert db.scalar(select(PlayerAward.id).where(PlayerAward.player_id == dup.id)) is not None
    assert db.scalar(select(RatingChange.id).where(RatingChange.player_id == dup.id)) is not None
    admin.post("/admin/merge", data={"keep": keep.id, "remove": dup.id})
    db.expire_all()
    assert not db.get(Player, keep.id).is_deleted and db.get(Player, dup.id).is_deleted
    checked = 0
    for table in Base.metadata.sorted_tables:
        for fk in table.foreign_keys:
            if fk.column.table.name == "players":
                left = db.execute(select(table).where(fk.parent == dup.id)).all()
                assert not left, f"{table.name}.{fk.parent.name} still points at the removed player"
                checked += 1
    assert checked >= 6
    assert not matches_service.decided_by_admin(
        db.get(Match, disputed.id)
    )  # still the opponent's own dispute
    assert not matches_service.decided_by_admin(db.get(Match, withdrawn.id))
    assert db.get(Match, counted.id).reporter_id == keep.id
    assert db.get(Match, disputed.id).status_changed_by_id == keep.id
