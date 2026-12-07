import pytest

from app.domain import elo


def test_start_values():
    assert elo.START == 1000.0
    assert elo.PROVISIONAL_MATCHES == 5


def test_expected_equal_ratings():
    assert elo.expected(1000, 1000) == pytest.approx(0.5)


def test_expected_400_apart():
    # 1 / (1 + 10 ** -1) = 10 / 11
    assert elo.expected(1400, 1000) == pytest.approx(10 / 11)
    assert elo.expected(1000, 1400) == pytest.approx(1 / 11)


def test_expected_200_apart():
    # 1 / (1 + 10 ** -0.5) = 0.759747
    assert elo.expected(1200, 1000) == pytest.approx(0.759747, abs=1e-6)


@pytest.mark.parametrize(("before", "k"), [(0, 40), (9, 40), (10, 24), (11, 24), (200, 24)])
def test_k_factor(before, k):
    assert elo.k_factor(before) == k


@pytest.mark.parametrize(
    ("w", "lost", "m"),
    [
        (1, 0, 1.0),
        (2, 1, 1.0),
        (3, 2, 1.0),
        (2, 0, 1.15),
        (3, 1, 1.15),
        (3, 0, 1.3),
        (5, 0, 1.6),
        (4, 1, 1.3),
    ],
)
def test_margin(w, lost, m):
    assert elo.margin(w, lost) == pytest.approx(m)


def test_deltas_new_players_3_1():
    # K 40, M 1.15, E 0.5: 40 * 1.15 * 0.5 = 23
    assert elo.deltas(1000, 1000, 0, 0, 3, 1) == pytest.approx((23.0, -23.0))


def test_deltas_best_of_one():
    # K 40, M 1.0, E 0.5: 20
    assert elo.deltas(1000, 1000, 0, 0, 1, 0) == pytest.approx((20.0, -20.0))


def test_deltas_settled_favourite_wins():
    # K 24, M 1.3, E 0.759747: 24 * 1.3 * 0.240253 = 7.4959
    win, lose = elo.deltas(1200, 1000, 20, 20, 3, 0)
    assert win == pytest.approx(7.4959, abs=1e-3)
    assert lose == pytest.approx(-7.4959, abs=1e-3)


def test_deltas_upset():
    # K 24, M 1.0 (2-1), the underdog expected 0.240253: 24 * 0.759747 = 18.2339
    win, lose = elo.deltas(1000, 1200, 20, 20, 2, 1)
    assert win == pytest.approx(18.2339, abs=1e-3)
    assert lose == pytest.approx(-18.2339, abs=1e-3)


def test_deltas_own_k_per_player():
    # New winner K 40, settled loser K 24, M 1.3, E 0.5: +26 and -15.6, so they don't cancel
    win, lose = elo.deltas(1000, 1000, 3, 30, 3, 0)
    assert win == pytest.approx(26.0)
    assert lose == pytest.approx(-15.6)
    # the K boundary: 10 matches before is already settled
    assert elo.deltas(1000, 1000, 9, 10, 3, 0) == pytest.approx((26.0, -15.6))
    assert elo.deltas(1000, 1000, 10, 9, 3, 0) == pytest.approx((15.6, -26.0))


def test_deltas_signs():
    win, lose = elo.deltas(1500, 900, 50, 50, 3, 0)
    assert win >= 0
    assert lose <= 0
