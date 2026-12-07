import pytest

from app.domain import tiers


def test_ladder():
    assert [t.name for t in tiers.TIERS] == [
        "Bachelor Student",
        "Master Student",
        "PhD Student",
        "Postdoc",
        "Junior Professor",
        "Professor",
        "Nobel Laureate",
    ]
    assert [t.floor for t in tiers.TIERS] == [float("-inf"), 850, 950, 1050, 1150, 1250, 1400]


def test_everyone_starts_as_phd_student():
    assert tiers.tier_for(1000.0).name == "PhD Student"


@pytest.mark.parametrize(
    ("rating", "name"),
    [
        (-500, "Bachelor Student"),
        (849.99, "Bachelor Student"),
        (850, "Master Student"),
        (949.9, "Master Student"),
        (950, "PhD Student"),
        (1049.9, "PhD Student"),
        (1050, "Postdoc"),
        (1149.9, "Postdoc"),
        (1150, "Junior Professor"),
        (1249.9, "Junior Professor"),
        (1250, "Professor"),
        (1399.9, "Professor"),
        (1400, "Nobel Laureate"),
        (2500, "Nobel Laureate"),
    ],
)
def test_tier_for(rating, name):
    assert tiers.tier_for(rating).name == name


def test_tier_floor_inclusive():
    assert tiers.tier_for(1150).name == "Junior Professor"
    assert tiers.tier_for(1149.999).name == "Postdoc"


def test_next_tier():
    assert tiers.next_tier(1000).name == "Postdoc"
    assert tiers.next_tier(1150).name == "Professor"
    assert tiers.next_tier(0).name == "Master Student"
    assert tiers.next_tier(1400) is None


def test_tier_is_frozen():
    with pytest.raises(AttributeError):
        tiers.TIERS[1].floor = 0  # type: ignore[misc]


def test_progress_halfway():
    p = tiers.progress(1100)
    assert p.tier.name == "Postdoc"
    assert p.next.name == "Junior Professor"
    assert p.points_to_next == pytest.approx(50)
    assert p.fraction == pytest.approx(0.5)


def test_progress_on_floor_is_zero():
    p = tiers.progress(1250)
    assert p.tier.name == "Professor"
    assert p.points_to_next == pytest.approx(150)
    assert p.fraction == 0.0


def test_progress_wide_tier():
    # Professor spans 1250..1400
    assert tiers.progress(1325).fraction == pytest.approx(0.5)
    assert tiers.progress(1399).fraction == pytest.approx(149 / 150)


def test_progress_top_tier():
    p = tiers.progress(1500)
    assert p.tier.name == "Nobel Laureate"
    assert p.next is None
    assert p.points_to_next == 0.0
    assert p.fraction == 1.0


def test_progress_lowest_tier_is_measured_over_100_points():
    p = tiers.progress(800)
    assert p.tier.name == "Bachelor Student"
    assert p.next.name == "Master Student"
    assert p.points_to_next == pytest.approx(50)
    assert p.fraction == pytest.approx(0.5)
    deep = tiers.progress(500)
    assert deep.fraction == 0.0
    assert deep.points_to_next == pytest.approx(350)
