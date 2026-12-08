"""The admin page: disputes, void and correct, and merging players."""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import Base
from app.models import Match, Player, PlayerAward, RatingChange, Token
from app.services import matches as matches_service
from app.timeutil import utcnow
from tests.conftest import login
from tests.factories import make_match, make_player


@pytest.fixture
def admin(client):
    login(client, "Root", admin=True)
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
    assert len(admin_routes(app)) == 9


def test_admin_routes_hidden(app, client):
    routes = admin_routes(app)
    for method, path in routes:  # signed out
        assert client.request(method, path, data={}).status_code == 404, (method, path)
    login(client, "Ada")  # signed in, not an admin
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


def test_admin_link_in_nav(admin, client):
    html = admin.get("/").text
    assert re.search(r'<nav class="topnav".*?<a href="/admin">Admin</a>', html, re.S)
    assert 'href="/admin"' in admin.get("/me").text  # the settings page, for the phone layout
    visitor = anonymous_client(admin)
    assert 'href="/admin"' not in visitor.get("/").text
    login(visitor, "Bob")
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


def test_merge_refuses_an_id_sqlite_cannot_store(admin, db):
    keep = make_player(db, "Ada")
    db.commit()
    response = admin.post("/admin/merge", data={"keep": keep.id, "remove": "9" * 30})
    assert response.status_code == 422 and "Pick both players" in response.text


def test_merge_moves_matches_and_rebuilds(admin, db, settings):
    keep, dup, carl = (
        make_player(db, "Keep"),
        make_player(db, "Dup", password="correct horse", admin=True),
        make_player(db, "Carl"),
    )
    make_match(db, dup, carl, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(hours=3))
    make_match(db, carl, keep, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(hours=2))
    db.commit()
    response = admin.post("/admin/merge", data={"keep": keep.id, "remove": dup.id}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == f"/admin?merged={keep.id}#merge-h"
    page = admin.get(f"/admin?merged={keep.id}")
    assert page.status_code == 200 and "Merged into Keep." in page.text
    db.expire_all()
    removed = db.get(Player, dup.id)
    assert removed.is_deleted and removed.display_name == "Former player"
    assert removed.password_hash is None and not removed.is_admin
    assert removed.matches_played == 0 and removed.rating == 1000
    kept = db.get(Player, keep.id)
    assert kept.matches_played == 2 and (kept.wins, kept.losses) == (1, 1)
    assert kept.is_admin  # a merge joins two accounts of one person, so the admin rights stay


def test_merge_refused(admin, db):
    ada, bob, carl = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Carl")
    make_match(db, ada, bob)
    db.commit()
    response = admin.post("/admin/merge", data={"keep": ada.id, "remove": bob.id})
    assert response.status_code == 422 and "played each other" in response.text
    db.expire_all()
    assert not db.get(Player, bob.id).is_deleted and db.get(Player, bob.id).display_name == "Bob"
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
        make_player(db, "Dup", password="correct horse", admin=True),
        make_player(db, "Carl"),
    )
    disputed = make_match(db, carl, dup, games=[(11, 5), (11, 7)])
    withdrawn = make_match(db, dup, carl, games=[(11, 5), (11, 7)])
    counted = make_match(db, dup, carl, games=[(11, 5), (11, 7)], played_at=utcnow() - timedelta(days=1))
    db.commit()
    matches_service.dispute(db, settings, disputed, dup, "Wrong score")
    matches_service.withdraw(db, settings, withdrawn, dup)
    invited = make_player(db, "Invited")
    invited.invited_by_id = dup.id
    db.add_all(
        [
            Token(kind="invite", token_hash="a" * 64, created_by_id=dup.id),
            Token(kind="reset", token_hash="b" * 64, player_id=dup.id, created_by_id=dup.id),
        ]
    )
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


def test_merge_keeps_admin_decision(admin, db, settings):
    """An admin voids a match, then is merged into the reporter: the void stays an admin's decision, though
    `status_changed_by_id` now reads like the reporter's own withdrawal."""
    ann, bob = make_player(db, "Ann"), make_player(db, "Bob")
    helper = make_player(db, "Helper", admin=True)
    match = make_match(db, ann, bob, games=[(11, 5), (11, 7)])
    db.commit()
    matches_service.admin_set_status(db, settings, match, helper, "void")
    admin.post("/admin/merge", data={"keep": ann.id, "remove": helper.id})
    db.expire_all()
    match = db.get(Match, match.id)
    assert (match.status, match.status_changed_by_id) == ("void", ann.id)
    assert matches_service.decided_by_admin(match)
    assert not matches_service.can_withdraw(match, db.get(Player, ann.id), utcnow())


def test_merge_clears_self_invite(admin, db, settings):
    """`keep` was invited by `dup`; after the merge `keep` can't be its own inviter."""
    keep, dup = make_player(db, "Keep"), make_player(db, "Dup")
    keep.invited_by_id = dup.id
    other = make_player(db, "Other")
    other.invited_by_id = dup.id
    db.commit()
    admin.post("/admin/merge", data={"keep": keep.id, "remove": dup.id})
    db.expire_all()
    assert db.get(Player, keep.id).invited_by_id is None
    assert db.get(Player, other.id).invited_by_id == keep.id


def test_merge_keeps_admin_rights(admin, db):
    keep, dup = make_player(db, "Keep"), make_player(db, "Dup", admin=True)
    plain, other = make_player(db, "Plain"), make_player(db, "Other")
    db.commit()
    admin.post("/admin/merge", data={"keep": keep.id, "remove": dup.id})
    admin.post("/admin/merge", data={"keep": plain.id, "remove": other.id})
    db.expire_all()
    assert db.get(Player, keep.id).is_admin and not db.get(Player, dup.id).is_admin
    assert not db.get(Player, plain.id).is_admin


def test_merge_moves_tokens_and_drops_reset_links(admin, db):
    keep, dup = make_player(db, "Keep"), make_player(db, "Dup")
    db.add_all(
        [
            Token(kind="invite", token_hash="a" * 64, created_by_id=dup.id),
            Token(kind="reset", token_hash="b" * 64, player_id=dup.id, created_by_id=dup.id),
        ]
    )
    db.commit()
    admin.post("/admin/merge", data={"keep": keep.id, "remove": dup.id})
    db.expire_all()
    left = db.scalars(select(Token).where(Token.kind != "poster")).all()
    assert [(t.kind, t.created_by_id) for t in left] == [("invite", keep.id)]  # the invite lives on


def test_poster_page_has_one_qr_of_the_join_link(admin, db):
    page = admin.get("/admin/poster")
    assert page.status_code == 200 and page.text.count("<svg") >= 2  # the sprite and the QR code
    token = db.scalar(select(Token.plain).where(Token.kind == "poster"))
    assert f"http://testserver/join?t={token}" in page.text
    assert "Join the ITP Open ladder" in page.text
    assert admin.get("/admin/poster").text.count(token) == page.text.count(token)  # same poster again


def test_poster_prints_without_chrome():
    css = Path("app/static/css/app.css").read_text()
    printed = css[css.index("@media print") :]
    for selector in (".site-header", ".site-footer", ".tabbar"):
        assert selector in printed
    assert "A4" in printed


def test_renew_makes_the_old_link_fail(admin, db):
    admin.get("/admin/poster")
    old = db.scalar(select(Token.plain).where(Token.kind == "poster"))
    visitor = anonymous_client(admin)
    assert visitor.get(f"/join?t={old}", follow_redirects=False).status_code == 303
    response = admin.post("/admin/poster/renew", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/admin?renewed=1"
    assert "old poster has stopped working" in admin.get("/admin?renewed=1").text
    assert visitor.get(f"/join?t={old}").status_code == 400
    db.expire_all()
    new = db.scalar(select(Token.plain).where(Token.kind == "poster"))
    assert new != old and visitor.get(f"/join?t={new}", follow_redirects=False).status_code == 303


def test_admin_page_offers_poster_and_reset(admin):
    page = admin.get("/admin").text
    assert 'href="/admin/poster"' in page and 'action="/admin/poster/renew"' in page
    assert 'action="/admin/resets"' in page and 'data-confirm="renew-dialog"' in page


def test_reset_link_from_admin_resets_once_and_signs_in(admin, db):
    ada = make_player(db, "Ada", password="old password")
    db.commit()
    page = admin.post("/admin/resets", data={"player": str(ada.id)})
    assert page.status_code == 200 and 'data-copy="reset-link"' in page.text and "Reset link for" in page.text
    path = re.search(r'value="http://testserver(/auth/reset\?t=[^"]+)"', page.text).group(1)
    assert page.text.count("<svg") >= 3  # sprite, avatar of the header and the QR code
    visitor = anonymous_client(admin)
    token = path.split("t=")[1]
    data = {"t": token, "password": "a new password", "password2": "a new password"}
    assert visitor.post("/auth/reset", data=data, follow_redirects=False).status_code == 303
    assert visitor.get("/me").status_code == 200  # signed in as Ada
    assert anonymous_client(admin).post("/auth/reset", data=data).status_code == 400


def test_reset_link_shown_only_by_the_post(admin, db):
    ada = make_player(db, "Ada", password="x" * 9)
    db.commit()
    admin.post("/admin/resets", data={"player": str(ada.id)})
    assert "/auth/reset?t=" not in admin.get("/admin").text


@pytest.mark.parametrize("player", ["", "abc", "999", "9" * 30, "\u0663"])
def test_reset_link_needs_a_player(admin, db, player):
    response = admin.post("/admin/resets", data={"player": player})
    assert response.status_code == 422 and "Pick a player" in response.text
    assert db.scalar(select(Token.id).where(Token.kind == "reset")) is None


def test_reset_link_for_a_deleted_player_is_refused(admin, db):
    gone = make_player(db, "Gone")
    gone.deleted_at = utcnow()
    db.commit()
    response = admin.post("/admin/resets", data={"player": str(gone.id)})
    assert response.status_code == 422 and db.scalar(select(Token.id).where(Token.kind == "reset")) is None


def admin_flags(db):
    db.expire_all()
    return {p.display_name: p.is_admin for p in db.scalars(select(Player))}


def test_admins_section_lists_admins_and_hides_own_revoke(admin, db):
    other = make_player(db, "Other", admin=True)
    make_player(db, "Plain")
    db.commit()
    html = admin.get("/admin").text
    assert 'id="admins-h"' in html and "(you)" in html
    assert html.count('name="grant" value="0"') == 1  # Other only, never yourself
    assert f'name="player_id" value="{other.id}"' in html
    select_html = re.search(r'<select id="admin-player".*?</select>', html, re.S).group()
    assert "Plain" in select_html and "Other" not in select_html and "Root" not in select_html


def test_grant_and_revoke_admin(admin, db):
    plain = make_player(db, "Plain")
    db.commit()
    response = admin.post("/admin/admins", data={"player_id": plain.id, "grant": "1"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/admin?granted={plain.id}#admins-h"
    assert "Plain is now an admin." in admin.get(f"/admin?granted={plain.id}").text
    assert admin_flags(db)["Plain"]
    response = admin.post("/admin/admins", data={"player_id": plain.id, "grant": "0"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/admin?revoked={plain.id}#admins-h"
    assert "Plain is no longer an admin." in admin.get(f"/admin?revoked={plain.id}").text
    assert not admin_flags(db)["Plain"]


def test_admin_flash_ignores_bad_ids(admin, db):
    gone = make_player(db, "Gone")
    gone.deleted_at = utcnow()
    db.commit()
    for query in (
        "granted=x",
        "revoked=999",
        "merged=",
        f"merged={gone.id}",
        f"granted={gone.id}",
        "merged=" + "9" * 30,
    ):
        response = admin.get(f"/admin?{query}")
        assert response.status_code == 200, query
        assert 'role="status"' not in response.text, query


def test_cannot_revoke_self(admin, db):
    root = db.scalars(select(Player).where(Player.display_name == "Root")).one()
    response = admin.post("/admin/admins", data={"player_id": root.id, "grant": "0"})
    assert response.status_code == 422 and "own admin rights" in response.text
    assert admin_flags(db)["Root"]


def test_grant_deleted_refused(admin, db):
    gone = make_player(db, "Gone")
    gone.deleted_at = utcnow()
    db.commit()
    response = admin.post("/admin/admins", data={"player_id": gone.id, "grant": "1"})
    assert response.status_code == 422 and "deleted" in response.text
    assert not admin_flags(db)["Gone"]


def test_admins_form_refuses_bad_input(admin, db):
    plain = make_player(db, "Plain")
    db.commit()
    for data in (
        {},
        {"player_id": "x", "grant": "1"},
        {"player_id": 999, "grant": "1"},
        {"player_id": plain.id},
    ):
        assert admin.post("/admin/admins", data=data).status_code == 422, data
    assert not admin_flags(db)["Plain"]


def test_service_set_admin_needs_an_admin_actor(db, settings):
    from app.services import admin as service

    plain, other = make_player(db, "Plain"), make_player(db, "Other")
    db.commit()
    with pytest.raises(service.AdminError, match="Only admins"):
        service.set_admin(db, settings, plain, other, True)
