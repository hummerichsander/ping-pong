from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.domain import awards
from app.domain.awards import AWARDS, BY_CODE, RARITY_ORDER, RULES, AwardTracker, MatchFacts

BERLIN = ZoneInfo("Europe/Berlin")
NOON = datetime(2026, 3, 10, 12, 0, tzinfo=BERLIN)

BASE = MatchFacts(
    player_id=1,
    opponent_id=2,
    won=True,
    played_local=NOON,
    best_of=3,
    detailed=True,
    games=((11, 7), (11, 8)),
    rating_before=1000.0,
    opponent_rating_before=1000.0,
    rating_after=1010.0,
)


def facts(**changes) -> MatchFacts:
    return replace(BASE, **changes)


def feed(tracker: AwardTracker, matches: list[MatchFacts]) -> list[list[str]]:
    return [tracker.observe(m) for m in matches]


def last(matches: list[MatchFacts]) -> list[str]:
    """Feed all matches to a fresh tracker and return the codes earned by the final one."""
    return feed(AwardTracker(), matches)[-1]


def results(*won: bool, opponent_id: int = 2) -> list[MatchFacts]:
    """A run of matches with the given results, each one a day apart."""
    return [
        facts(won=w, opponent_id=opponent_id, played_local=NOON + timedelta(days=i))
        for i, w in enumerate(won)
    ]


def distinct_opponents(n: int) -> list[MatchFacts]:
    return [facts(opponent_id=100 + i, played_local=NOON + timedelta(days=i)) for i in range(n)]


def test_catalogue():
    assert len(AWARDS) == 18
    assert len({a.code for a in AWARDS}) == 18
    assert list(BY_CODE) == [a.code for a in AWARDS]
    assert AWARDS[0].code == "first_contact"
    assert AWARDS[-1].code == "escape_velocity"
    assert {a.rarity for a in AWARDS} <= set(RARITY_ORDER)
    assert RARITY_ORDER == {"gold": 0, "blue": 1, "paper": 2}
    assert BY_CODE["avogadro"].rarity == "gold"
    assert BY_CODE["noether"].name == "Noether's Theorem"


def test_rules_cover_all_awards():
    assert set(RULES) == set(BY_CODE)


def test_first_contact():
    assert "first_contact" in last([facts()])
    # Every player's first match counts, win or lose.
    assert "first_contact" in last([facts(won=False)])


def test_critical_mass():
    assert "critical_mass" in last(distinct_opponents(25))
    assert "critical_mass" not in last(distinct_opponents(24))


def test_avogadro():
    ms = distinct_opponents(100)
    assert "avogadro" in last(ms)
    assert "avogadro" not in last(ms[:99])


def test_five_sigma():
    assert "five_sigma" in last(results(*[True] * 5))
    assert "five_sigma" not in last(results(*[True] * 4))


def test_five_sigma_reset():
    # A loss breaks the streak, so the five wins after it start from zero.
    assert "five_sigma" not in last(results(True, True, True, True, False, True))
    assert "five_sigma" not in last(results(True, True, True, True, False, True, True, True, True))
    assert "five_sigma" in last(results(True, True, True, True, False, True, True, True, True, True))


def test_perpetual_motion():
    assert "perpetual_motion" in last(results(*[True] * 10))
    assert "perpetual_motion" not in last(results(*[True] * 9))
    assert "perpetual_motion" not in last(results(*[True] * 9, False))


def test_gravitational_collapse():
    assert "gravitational_collapse" in last(results(*[False] * 5))
    assert "gravitational_collapse" not in last(results(*[False] * 4))
    assert "gravitational_collapse" not in last(results(False, False, False, False, True, False))


def test_quantum_tunneling():
    assert "quantum_tunneling" in last([facts(opponent_rating_before=1150.0)])
    assert "quantum_tunneling" not in last([facts(opponent_rating_before=1149.9)])


def test_quantum_tunneling_needs_a_win():
    assert "quantum_tunneling" not in last([facts(won=False, opponent_rating_before=1300.0)])


def test_perfect_vacuum():
    assert "perfect_vacuum" in last([facts(games=((11, 7), (11, 0)))])
    assert "perfect_vacuum" not in last([facts(games=((11, 7), (11, 1)))])


def test_perfect_vacuum_must_be_won_by_the_player():
    assert "perfect_vacuum" not in last([facts(won=False, games=((0, 11), (7, 11)))])


def test_superposition():
    assert "superposition" in last([facts(games=((11, 7), (13, 11)))])
    assert "superposition" not in last([facts(games=((11, 7), (12, 10)))])


def test_superposition_needs_a_won_game():
    assert "superposition" not in last([facts(won=False, games=((11, 13), (9, 11)))])


def test_phase_transition():
    assert "phase_transition" in last([facts(games=((8, 11), (11, 5), (11, 9)))])
    assert "phase_transition" in last([facts(best_of=5, games=((8, 11), (11, 5), (9, 11), (11, 9), (11, 3)))])
    # Won the first game: no comeback.
    assert "phase_transition" not in last([facts(games=((11, 8), (5, 11), (11, 9)))])


def test_phase_transition_needs_a_win_and_a_short_format():
    assert "phase_transition" not in last([facts(won=False, games=((8, 11), (5, 11)))])
    assert "phase_transition" not in last([facts(best_of=1, games=((8, 11),))])
    assert "phase_transition" not in last(
        [facts(best_of=7, games=((8, 11), (11, 5), (11, 9), (11, 3), (11, 4)))]
    )


def test_maximum_entropy():
    assert "maximum_entropy" in last(distinct_opponents(8))
    assert "maximum_entropy" not in last(distinct_opponents(7))


def test_maximum_entropy_counts_distinct_opponents():
    assert "maximum_entropy" not in last(distinct_opponents(7) + results(True, True, True))


def test_entanglement():
    assert "entanglement" in last(results(*[True, False] * 5))
    assert "entanglement" not in last(results(*[True, False] * 4 + [True]))


def test_noether():
    # 5-5 against one opponent counts.
    assert "noether" in last(results(*[True, False] * 5))


def test_noether_even_record_only():
    # 5-4 and 4-5 don't, 4-4 is below the threshold, and 6-5 is no longer even.
    assert "noether" not in last(results(*[True, False] * 4 + [True]))
    assert "noether" not in last(results(*[False, True] * 4 + [False]))
    assert "noether" not in last(results(*[True, False] * 4))
    assert "noether" not in last(results(*[True, False] * 5 + [True]))


def test_noether_looks_at_one_opponent():
    five_wins = results(*[True] * 5, opponent_id=2)
    five_losses = results(*[False] * 5, opponent_id=3)
    assert "noether" not in last(five_wins + five_losses)


def test_uncertainty():
    assert "uncertainty" in last(results(True, False, True, False, True, False))
    assert "uncertainty" in last(results(False, True, False, True, False, True))
    assert "uncertainty" not in last(results(True, False, True, False, True))
    assert "uncertainty" not in last(results(True, False, True, True, False, True))


def test_uncertainty_looks_at_the_last_six():
    assert "uncertainty" in last(results(True, True, True, False, True, False, True, False))


def test_brownian_motion():
    day = datetime(2026, 3, 10, 9, 0, tzinfo=BERLIN)
    five = [facts(played_local=day + timedelta(hours=i)) for i in range(5)]
    assert "brownian_motion" in last(five)
    assert "brownian_motion" not in last(five[:4])


def test_brownian_local_day():
    # In summer Berlin is UTC+2, so these five matches straddle midnight UTC but share one local day.
    utc = [
        datetime(2026, 7, 14, 22, 30, tzinfo=UTC),
        datetime(2026, 7, 14, 23, 30, tzinfo=UTC),
        datetime(2026, 7, 15, 0, 30, tzinfo=UTC),
        datetime(2026, 7, 15, 1, 30, tzinfo=UTC),
        datetime(2026, 7, 15, 5, 0, tzinfo=UTC),
    ]
    same_day = [facts(played_local=t.astimezone(BERLIN)) for t in utc]
    assert {m.played_local.date() for m in same_day} == {datetime(2026, 7, 15).date()}
    assert "brownian_motion" in last(same_day)
    # Move the last match to the next local day (22:30 UTC is 00:30 local) and the award is missed.
    next_day = same_day[:4] + [
        facts(played_local=datetime(2026, 7, 15, 22, 30, tzinfo=UTC).astimezone(BERLIN))
    ]
    assert "brownian_motion" not in last(next_day)


def test_dark_matter_boundary():
    at = lambda h, m: facts(played_local=datetime(2026, 3, 10, h, m, tzinfo=BERLIN))  # noqa: E731
    assert "dark_matter" in last([at(20, 0)])
    assert "dark_matter" in last([at(23, 59)])
    assert "dark_matter" not in last([at(19, 59)])


def test_cosmic_dawn_boundary():
    at = lambda h, m: facts(played_local=datetime(2026, 3, 10, h, m, tzinfo=BERLIN))  # noqa: E731
    assert "cosmic_dawn" in last([at(8, 59)])
    assert "cosmic_dawn" in last([at(0, 0)])
    assert "cosmic_dawn" not in last([at(9, 0)])


def test_escape_velocity():
    assert "escape_velocity" in last([facts(rating_after=1150.0)])
    assert "escape_velocity" not in last([facts(rating_after=1149.9)])


def test_a_second_qualifying_match_does_not_award_again():
    tracker = AwardTracker()
    first = tracker.observe(facts(rating_after=1160.0))
    assert "first_contact" in first
    assert "escape_velocity" in first
    second = tracker.observe(facts(rating_after=1170.0))
    assert "first_contact" not in second
    assert "escape_velocity" not in second


def test_only_new_codes_in_awards_order():
    tracker = AwardTracker()
    codes = tracker.observe(
        facts(
            played_local=datetime(2026, 3, 10, 21, 0, tzinfo=BERLIN),
            opponent_rating_before=1200.0,
            rating_after=1160.0,
            games=((11, 0), (13, 11)),
        )
    )
    order = [a.code for a in AWARDS]
    assert codes == sorted(codes, key=order.index)
    assert codes == [
        "first_contact",
        "quantum_tunneling",
        "perfect_vacuum",
        "superposition",
        "dark_matter",
        "escape_velocity",
    ]


@pytest.mark.parametrize("code", ["perfect_vacuum", "superposition", "phase_transition"])
def test_quick_entry_never_earns_game_awards(code):
    quick = facts(detailed=False, games=())
    assert code not in last([quick])
    # Even if game scores were somehow present, a quick-entry match is ignored.
    sneaky = {
        "perfect_vacuum": ((11, 0),),
        "superposition": ((13, 11),),
        "phase_transition": ((8, 11), (11, 5), (11, 9)),
    }[code]
    assert code not in last([facts(detailed=False, games=sneaky)])


def test_quick_entry_still_earns_other_awards():
    assert "first_contact" in last([facts(detailed=False, games=())])


def test_both_players_have_their_own_history():
    tracker = AwardTracker()
    a = tracker.observe(facts(player_id=1, opponent_id=2, won=True))
    b = tracker.observe(facts(player_id=2, opponent_id=1, won=False))
    assert "first_contact" in a
    assert "first_contact" in b
    assert "first_contact" not in tracker.observe(facts(player_id=1, opponent_id=2))


def test_module_exports():
    assert awards.BY_CODE is BY_CODE
