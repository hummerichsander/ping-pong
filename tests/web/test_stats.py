"""Stats, Awards, Archive and About: the queries behind them and the four pages."""

from datetime import date, datetime, timedelta

from markupsafe import escape

from app.models import PlayerAward
from app.services import queries, seed
from app.services.ledger import rebuild
from tests.factories import make_match, make_player

NOW = datetime(2026, 12, 7, 12, 0)  # a Monday


def test_heatmap_local(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, ada, bob, played_at=datetime(2026, 1, 12, 19, 30))  # Monday, 20:30 in Berlin (CET)
    make_match(db, ada, bob, played_at=datetime(2026, 7, 14, 21, 30))  # Tuesday, 23:30 (CEST)
    make_match(db, ada, bob, played_at=datetime(2026, 7, 14, 22, 30))  # Wednesday 00:30 locally
    make_match(db, ada, bob, played_at=datetime(2026, 1, 13, 9, 0), status="void")
    rebuild(db, settings)
    db.commit()

    grid = queries.heatmap(db, settings)

    assert len(grid) == 7 and all(len(row) == 24 for row in grid)
    assert grid[0][20] == 1 and grid[0][19] == 0
    assert grid[1][23] == 1
    assert grid[2][0] == 1
    assert sum(map(sum, grid)) == 3  # the void match is not counted


def test_weekly_counts(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, ada, bob, played_at=datetime(2026, 12, 6, 12))  # Sunday of last week
    make_match(db, ada, bob, played_at=datetime(2026, 12, 7, 5))  # Monday, this week
    make_match(db, ada, bob, played_at=datetime(2026, 12, 7, 9))
    make_match(db, ada, bob, played_at=datetime(2026, 8, 1, 9))  # more than 16 weeks ago
    rebuild(db, settings)
    db.commit()

    weeks = queries.weekly_counts(db, settings, weeks=16, now=NOW)

    assert len(weeks) == 16
    assert weeks[-1].start == date(2026, 12, 7) and weeks[-1].count == 2
    assert weeks[-2].start == date(2026, 11, 30) and weeks[-2].count == 1
    assert weeks[0].start == date(2026, 8, 24)
    assert sum(w.count for w in weeks) == 3


def test_upsets_use_before(db, settings):
    low, high = make_player(db, "Low"), make_player(db, "High")
    t = datetime(2026, 9, 1, 12)
    for i in range(6):  # High pulls well ahead
        make_match(db, high, low, played_at=t + timedelta(hours=i))
    upset = make_match(db, low, high, games=[(11, 9), (11, 9)], played_at=t + timedelta(days=1))
    for i in range(14):  # afterwards Low overtakes High, so the live gap is negative
        make_match(db, low, high, played_at=t + timedelta(days=2, hours=i))
    rebuild(db, settings)
    db.commit()
    db.refresh(low), db.refresh(high)
    assert low.rating > high.rating

    rows = queries.biggest_upsets(db)

    assert rows[0].match_id == upset.id
    assert rows[0].winner.id == low.id and rows[0].loser.id == high.id
    assert rows[0].gap >= queries.UPSET_GAP
    assert rows[0].gap == rows[0].loser_before - rows[0].winner_before
    assert (rows[0].games_won, rows[0].games_lost) == (2, 0)
    assert [r.gap for r in rows] == sorted((r.gap for r in rows), reverse=True)


def test_upsets_empty_without_gap(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, ada, bob)
    rebuild(db, settings)
    db.commit()
    assert queries.biggest_upsets(db) == []


def test_longest_games_detailed_and_counted_only(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    t = datetime(2026, 11, 1, 12)
    make_match(db, ada, bob, games=[(11, 5), (16, 14)], played_at=t)
    make_match(db, bob, ada, games=[(11, 3), (9, 11), (21, 19)], played_at=t + timedelta(hours=1))
    make_match(db, ada, bob, games=[(30, 28), (11, 0)], played_at=t + timedelta(hours=2), status="void")
    make_match(db, ada, bob, quick=(2, 0), played_at=t + timedelta(hours=3))
    rebuild(db, settings)
    db.commit()

    rows = queries.longest_games(db, n=2)

    assert [(r.winner_points, r.loser_points, r.total) for r in rows] == [(21, 19, 40), (16, 14, 30)]
    assert rows[0].winner.id == bob.id and rows[0].loser.id == ada.id and rows[0].number == 3


def test_rivalries(db, settings):
    ada, bob, cy = make_player(db, "Ada"), make_player(db, "Bob"), make_player(db, "Cy")
    t = datetime(2026, 11, 1, 12)
    for i in range(3):
        make_match(db, ada, bob, played_at=t + timedelta(hours=i))
    make_match(db, bob, ada, played_at=t + timedelta(hours=4))
    make_match(db, ada, cy, played_at=t + timedelta(hours=5))  # a single match is no rivalry
    rebuild(db, settings)
    db.commit()

    rows = queries.rivalries(db)

    assert len(rows) == 1
    assert {rows[0].first.id, rows[0].second.id} == {ada.id, bob.id}
    assert rows[0].played == 4
    assert {rows[0].first_wins, rows[0].second_wins} == {3, 1}


def test_award_holders_order_and_deleted(db, settings):
    ada, bob = make_player(db, "Ada"), make_player(db, "Bob")
    make_match(db, ada, bob, games=[(11, 0), (11, 0)], played_at=datetime(2026, 11, 1, 12))
    rebuild(db, settings)
    bob.deleted_at = datetime(2026, 11, 2)
    db.commit()

    entries = queries.award_holders(db)

    assert len(entries) == 18
    rarities = [e.award.rarity for e in entries]
    assert rarities == sorted(rarities, key=["gold", "blue", "paper"].index)
    by_code = {e.award.code: e for e in entries}
    assert [h.player.id for h in by_code["perfect_vacuum"].holders] == [ada.id]
    assert [h.player.id for h in by_code["first_contact"].holders] == [ada.id]  # Bob is deleted
    assert by_code["avogadro"].holders == []
    gold = [e for e in entries if e.award.rarity == "gold"]
    assert [len(e.holders) for e in gold] == sorted(len(e.holders) for e in gold)
    assert db.query(PlayerAward).filter_by(code="first_contact").count() == 2


def seeded(db, settings):
    seed.seed(db, settings, players=8, matches=80)
    db.commit()


def test_pages_render_on_empty_database(client):
    for path in ("/stats", "/awards", "/semesters", "/about"):
        response = client.get(path)
        assert response.status_code == 200, path
    assert "No upsets yet" in client.get("/stats").text
    assert "Nothing to look back on yet" in client.get("/semesters").text
    assert "Nobody yet" in client.get("/awards").text


def test_pages_render_on_seeded_database(client, db, settings):
    seeded(db, settings)
    stats = client.get("/stats").text
    assert "Matches per week" in stats and 'class="bar-chart"' in stats and 'class="heatmap"' in stats
    assert "Longest games" in stats and "Top rivalries" in stats
    awards = client.get("/awards").text
    assert awards.count('class="coin coin-') == 18
    about = client.get("/about").text
    assert "Elo, for physicists" in about and "Nobel Laureate" in about and "40" in about and "24" in about
    for award in queries.AWARDS:
        assert str(escape(award.name)) in about


def test_archive_pages(client, db, settings):
    seeded(db, settings)
    index = client.get("/semesters").text
    past = queries.past_semesters(db, settings)
    assert past, "the seed covers 120 days, so at least one semester is over or still the current one"
    for summary in past:
        page = client.get(f"/semesters/{summary.semester.key}")
        assert page.status_code == 200
        assert summary.semester.label in page.text and "Final table" in page.text
        assert f"/semesters/{summary.semester.key}" in index


def test_archive_unknown_or_current_semester_is_404(client, db, settings):
    seeded(db, settings)
    current = queries.current_semester(settings)
    assert client.get("/semesters/nonsense").status_code == 404
    assert client.get("/semesters/1999S").status_code == 404
    assert client.get(f"/semesters/{current.key}").status_code == 404
