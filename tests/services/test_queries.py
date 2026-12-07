"""Read-only queries for Home and the leaderboard."""

from datetime import datetime, timedelta

import pytest

from app.domain import tiers
from app.models import Match
from app.services import queries
from app.services.ledger import rebuild
from tests.factories import make_match, make_player

NOW = datetime(2026, 11, 10, 12, 0)  # inside WiSe 26/27, which starts 1 Oct


def play(db, settings, a, b, n, *, start=NOW - timedelta(days=20), step=timedelta(hours=3), quick=(2, 0)):
    """`a` beats `b` n times, from `start` on, then rebuild."""
    for i in range(n):
        make_match(db, a, b, quick=quick, played_at=start + i * step)
    rebuild(db, settings)


@pytest.fixture
def pair(db):
    return make_player(db, "Ada"), make_player(db, "Bob")


def test_empty_state(db, settings):
    board = queries.leaderboard(db, settings, "all", now=NOW)
    assert board.ranked == [] and board.visiting == []
    assert queries.podium(db) == [] and queries.latest_matches(db) == [] and queries.recent_awards(db) == []
    counters = queries.semester_counters(db, settings, now=NOW)
    assert (counters.matches, counters.players, counters.points, counters.awards) == (0, 0, 0, 0)
    assert counters.longest_game is None


def test_provisional_split(db, settings, pair):
    ada, bob = pair
    play(db, settings, ada, bob, 4)
    board = queries.leaderboard(db, settings, "all", now=NOW)
    assert board.ranked == []
    assert [r.player.display_name for r in board.visiting] == ["Ada", "Bob"]
    assert all(r.rank is None and r.to_rank == 1 for r in board.visiting)
    play(db, settings, ada, bob, 1, start=NOW - timedelta(days=5))
    board = queries.leaderboard(db, settings, "all", now=NOW)
    assert [(r.rank, r.player.display_name) for r in board.ranked] == [(1, "Ada"), (2, "Bob")]
    assert board.visiting == []


def test_ranked_order_and_totals(db, settings, pair):
    ada, bob = pair
    cy = make_player(db, "Cy")
    play(db, settings, ada, bob, 5)
    for i in range(5):
        make_match(db, bob, cy, played_at=NOW - timedelta(days=10, hours=-i))
    rebuild(db, settings)
    rows = queries.leaderboard(db, settings, "all", now=NOW).ranked
    assert [r.player.display_name for r in rows] == sorted(
        (r.player.display_name for r in rows),
        key=lambda n: -{p.display_name: p.rating for p in (ada, bob, cy)}[n],
    )
    top = rows[0]
    assert (top.matches, top.wins, top.losses) == (
        top.player.matches_played,
        top.player.wins,
        top.player.losses,
    )
    assert top.tier is tiers.tier_for(top.rating)


def test_seven_day_change(db, settings, pair):
    ada, bob = pair
    for i in range(5):
        make_match(db, ada, bob, played_at=NOW - timedelta(days=30, hours=-i))
    make_match(db, ada, bob, played_at=NOW - timedelta(days=2))
    rebuild(db, settings)
    from sqlalchemy import select

    from app.models import RatingChange

    last = db.scalars(
        select(RatingChange).where(RatingChange.player_id == ada.id).order_by(RatingChange.played_at.desc())
    ).first()
    rows = {r.player.display_name: r for r in queries.leaderboard(db, settings, "all", now=NOW).ranked}
    assert rows["Ada"].change == pytest.approx(last.rating_after - last.rating_before)
    # Nobody played in the last 7 days of a later "now": the change is 0, not missing.
    later = queries.leaderboard(db, settings, "all", now=NOW + timedelta(days=30)).ranked
    assert all(r.change == 0 for r in later)


def test_semester_view_ranks_by_gain(db, settings, pair):
    ada, bob = pair
    cy = make_player(db, "Cy")
    # Last semester (SoSe 26): Bob farms rating from Cy. This semester: Cy beats Bob.
    for i in range(6):
        make_match(db, bob, cy, played_at=datetime(2026, 6, 1, 10) + timedelta(hours=i))
    for i in range(5):
        make_match(db, cy, bob, played_at=datetime(2026, 10, 20, 10) + timedelta(hours=i))
    make_match(db, ada, bob, played_at=datetime(2026, 10, 25, 10))
    rebuild(db, settings)
    board = queries.leaderboard(db, settings, "semester", now=NOW)
    names = [r.player.display_name for r in board.ranked]
    assert names[0] == "Cy" and set(names) == {"Ada", "Bob", "Cy"}
    gains = [r.change for r in board.ranked]
    assert gains == sorted(gains, reverse=True)
    cy_row = board.ranked[0]
    assert (cy_row.matches, cy_row.wins, cy_row.losses) == (5, 5, 0)
    bob_row = next(r for r in board.ranked if r.player.display_name == "Bob")
    assert bob_row.matches == 6 and bob_row.wins == 0
    assert board.semester.key == "2026W"


def test_semester_view_empty(db, settings, pair):
    ada, bob = pair
    play(db, settings, ada, bob, 6, start=datetime(2026, 5, 1, 10))
    board = queries.leaderboard(db, settings, "semester", now=NOW)
    assert board.ranked == []
    assert board.visiting == []
    assert len(queries.leaderboard(db, settings, "all", now=NOW).ranked) == 2


def test_unknown_view(db, settings):
    with pytest.raises(ValueError):
        queries.leaderboard(db, settings, "year")


def test_deleted_players_are_left_out(db, settings, pair):
    ada, bob = pair
    play(db, settings, ada, bob, 5)
    bob.deleted_at = NOW
    db.flush()
    names = [r.player.display_name for r in queries.leaderboard(db, settings, "all", now=NOW).ranked]
    assert names == ["Ada"]
    assert [e.player.display_name for e in queries.podium(db)] == ["Ada"]


def test_ladder_places_players_in_tiers(db, settings, pair):
    ada, bob = pair
    play(db, settings, ada, bob, 3)
    ladder = queries.leaderboard(db, settings, "all", now=NOW).ladder
    assert [row.tier.name for row in ladder][0] == "Nobel Laureate" and ladder[-1].label == "< 850"
    placed = {p.display_name: row.tier.name for row in ladder for p in row.players}
    assert placed["Ada"] == tiers.tier_for(ada.rating).name


def test_podium_and_latest_matches(db, settings, pair):
    ada, bob = pair
    for i in range(7):
        make_match(db, ada, bob, games=[(11, 5), (11, 7)], played_at=NOW - timedelta(hours=10 - i))
    make_match(db, bob, ada, quick=(2, 0), played_at=NOW - timedelta(hours=1), status="disputed")
    rebuild(db, settings)
    podium = queries.podium(db, 6)
    assert [(e.rank, e.player.display_name) for e in podium] == [(1, "Ada"), (2, "Bob")]
    lines = queries.latest_matches(db, 4)
    assert len(lines) == 4
    assert all(line.winner.display_name == "Ada" for line in lines)  # the disputed match is not counted
    assert lines[0].played_at > lines[1].played_at
    assert lines[0].games_text == "11–5 11–7" and (lines[0].games_won, lines[0].games_lost) == (2, 0)
    assert lines[0].winner_change > 0 > lines[0].loser_change


def test_latest_matches_reads_scores_from_the_winners_side(db, settings, pair):
    ada, bob = pair
    make_match(db, ada, bob, games=[(5, 11), (11, 9), (3, 11)], played_at=NOW - timedelta(hours=1))
    rebuild(db, settings)
    (line,) = queries.latest_matches(db)
    assert line.winner.display_name == "Bob"
    assert line.games_text == "11–5 9–11 11–3"
    assert (line.games_won, line.games_lost) == (2, 1)


def test_upset_flag(db, settings, pair):
    ada, bob = pair
    for i in range(6):
        make_match(db, ada, bob, played_at=NOW - timedelta(days=3, hours=-i))
    make_match(db, bob, ada, played_at=NOW - timedelta(hours=1))
    rebuild(db, settings)
    first, *_ = queries.latest_matches(db, 2)
    assert first.winner.display_name == "Bob" and first.upset
    assert not queries.latest_matches(db, 2)[1].upset


def test_form_points(db, settings, pair):
    ada, bob = pair
    cy = make_player(db, "Cy")
    play(db, settings, ada, bob, 12)
    make_match(db, ada, cy, played_at=NOW - timedelta(days=1))
    rebuild(db, settings)
    form = queries.form_points(db, [ada.id, bob.id, cy.id], n=10)
    assert len(form[ada.id]) == 10 and len(form[bob.id]) == 10
    assert form[ada.id][-1] == pytest.approx(ada.rating)
    assert form[ada.id] == sorted(form[ada.id]) or len(set(form[ada.id])) > 1
    assert form[cy.id] == pytest.approx([1000.0, cy.rating])  # one match: the start rating and the result
    nobody = make_player(db, "Dee")
    assert queries.form_points(db, [nobody.id])[nobody.id] == []
    assert queries.form_points(db, []) == {}


def test_counters(db, settings, pair):
    ada, bob = pair
    make_match(db, ada, bob, games=[(11, 9), (15, 13)], played_at=NOW - timedelta(days=2))
    make_match(db, ada, bob, quick=(2, 0), played_at=NOW - timedelta(days=1))
    make_match(db, ada, bob, quick=(2, 0), played_at=datetime(2026, 3, 1, 10))  # last semester
    make_match(db, ada, bob, quick=(2, 0), played_at=NOW - timedelta(days=1), status="void")
    make_player(db, "Newbie")
    rebuild(db, settings)
    c = queries.semester_counters(db, settings, now=NOW)
    assert (c.matches, c.players, c.points) == (2, 2, 48)
    assert c.longest_game == "15–13" and c.matches_this_week == 2 and c.waiting == 1
    assert c.awards >= 1 and c.award_kinds == 18 and c.semester.key == "2026W"


def test_recent_awards_newest_first(db, settings, pair):
    ada, bob = pair
    make_match(db, ada, bob, played_at=NOW - timedelta(days=3))
    make_match(db, ada, bob, games=[(11, 0), (11, 0)], played_at=NOW - timedelta(days=1))
    rebuild(db, settings)
    lines = queries.recent_awards(db, 2)
    assert len(lines) == 2 and lines[0].earned_at >= lines[1].earned_at
    assert lines[0].earned_at == NOW - timedelta(days=1)


def test_rank_card(db, settings, pair):
    ada, bob = pair
    play(db, settings, ada, bob, 3)
    card = queries.rank_card(db, settings, ada, now=NOW)
    assert card.rank is None and card.to_rank == 2
    play(db, settings, ada, bob, 3, start=NOW - timedelta(days=2))
    card = queries.rank_card(db, settings, ada, now=NOW)
    assert card.rank == 1 and card.to_rank == 0
    assert card.tier is tiers.tier_for(ada.rating) and card.progress.tier is card.tier
    assert card.change > 0
    assert queries.rank_card(db, settings, bob, now=NOW).rank == 2


def test_matches_table_untouched(db, settings, pair):
    """The queries only read: no query changes a match."""
    ada, bob = pair
    play(db, settings, ada, bob, 5)
    before = [(m.id, m.status) for m in db.query(Match)]
    queries.leaderboard(db, settings, "semester", now=NOW)
    queries.semester_counters(db, settings, now=NOW)
    assert before == [(m.id, m.status) for m in db.query(Match)]


# --- Profile ---


def test_head_to_head_counts_wins_and_losses(db, settings, pair):
    ada, bob = pair
    cy = make_player(db, "Cy")
    make_match(db, ada, bob, played_at=NOW - timedelta(days=5))
    make_match(db, bob, ada, played_at=NOW - timedelta(days=4))  # Bob wins as reporter
    make_match(db, ada, bob, played_at=NOW - timedelta(days=3))
    make_match(db, cy, ada, played_at=NOW - timedelta(days=1))
    make_match(db, ada, cy, played_at=NOW - timedelta(days=2), status="void")  # doesn't count
    rebuild(db, settings)
    rows = queries.head_to_head(db, ada)
    assert [r.opponent.display_name for r in rows] == ["Cy", "Bob"]  # most recent first
    bob_row = rows[1]
    assert (bob_row.played, bob_row.wins, bob_row.losses) == (3, 2, 1)
    assert bob_row.last_played == NOW - timedelta(days=3)
    assert bob_row.win_rate == pytest.approx(2 / 3)
    assert (rows[0].played, rows[0].wins, rows[0].losses) == (1, 0, 1)


def test_nemesis_min_matches(db, settings, pair):
    ada, bob = pair
    for i in range(2):
        make_match(db, bob, ada, played_at=NOW - timedelta(days=5, hours=-i))
    rebuild(db, settings)
    rows = queries.head_to_head(db, ada)
    assert queries.nemesis(rows) is None  # lost twice only
    make_match(db, bob, ada, played_at=NOW - timedelta(days=4))
    rebuild(db, settings)
    found = queries.nemesis(queries.head_to_head(db, ada))
    assert found is not None and found.opponent.id == bob.id
    # Bob's favourite is Ada, and Ada has no favourite.
    assert queries.favourite(queries.head_to_head(db, bob)).opponent.id == ada.id
    assert queries.favourite(queries.head_to_head(db, ada)) is None
    assert queries.nemesis(queries.head_to_head(db, bob)) is None


def test_nemesis_is_the_lowest_win_rate(db, settings, pair):
    ada, bob = pair
    cy = make_player(db, "Cy")
    for i in range(4):  # Bob beats Ada 3 of 4, Cy beats her 4 of 4
        make_match(
            db, bob if i < 3 else ada, ada if i < 3 else bob, played_at=NOW - timedelta(days=9, hours=-i)
        )
        make_match(db, cy, ada, played_at=NOW - timedelta(days=8, hours=-i))
    rebuild(db, settings)
    assert queries.nemesis(queries.head_to_head(db, ada)).opponent.id == cy.id


def test_rating_history_leads_with_the_start_rating(db, settings, pair):
    ada, bob = pair
    assert queries.rating_history(db, ada) == []
    play(db, settings, ada, bob, 3)
    history = queries.rating_history(db, ada)
    assert len(history) == 4 and history[0] == 1000.0
    assert history == sorted(history) and history[-1] == pytest.approx(ada.rating)


def test_player_awards_marks_locked_ones(db, settings, pair):
    ada, bob = pair
    play(db, settings, ada, bob, 1)
    slots = {s.award.code: s for s in queries.player_awards(db, ada)}
    assert slots["first_contact"].earned_at is not None
    assert slots["avogadro"].earned_at is None
    assert len(slots) == len(queries.AWARDS)


def test_profile_of_a_player_without_matches(db, settings):
    ada = make_player(db, "Ada")
    data = queries.profile(db, settings, ada)
    assert data.rank is None and data.history == [] and data.head_to_head == [] and data.recent == []
    assert data.nemesis is None and data.favourite is None
    assert data.tier.name == "PhD Student"


def test_profile_rank_and_recent(db, settings, pair):
    ada, bob = pair
    play(db, settings, ada, bob, 5)
    data = queries.profile(db, settings, ada)
    assert data.rank == 1 and queries.profile(db, settings, bob).rank == 2
    assert len(data.recent) == 5 and data.recent[0].match.played_at >= data.recent[-1].match.played_at
    assert data.favourite is not None and data.favourite.opponent.id == bob.id
