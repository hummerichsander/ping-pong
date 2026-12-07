"""Rating tiers. See docs/spec.md, section Tiers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Tier:
    """A rating band that starts at `floor` (inclusive) and ends at the next tier's floor."""

    name: str
    floor: float


@dataclass(frozen=True)
class Progress:
    """Where a rating sits in its tier.

    `fraction` runs from 0 to 1 across the tier. The lowest tier has no floor, so it is measured over the
    100 points below the next tier's floor and is 0 below that. The top tier has no next tier: `next` is
    `None`, `points_to_next` is 0 and `fraction` is 1.
    """

    tier: Tier
    next: Tier | None
    points_to_next: float
    fraction: float


TIERS: tuple[Tier, ...] = (
    Tier("Bachelor Student", float("-inf")),
    Tier("Master Student", 850.0),
    Tier("PhD Student", 950.0),
    Tier("Postdoc", 1050.0),
    Tier("Junior Professor", 1150.0),
    Tier("Professor", 1250.0),
    Tier("Nobel Laureate", 1400.0),
)


_LOWEST_TIER_WIDTH = 100.0


def _index(r: float) -> int:
    return max(i for i, tier in enumerate(TIERS) if r >= tier.floor)


def tier_for(r: float) -> Tier:
    """The tier a rating belongs to; a rating exactly on a floor is in that tier."""
    return TIERS[_index(r)]


def next_tier(r: float) -> Tier | None:
    """The tier above the one `r` is in, or `None` for the top tier."""
    i = _index(r)
    return TIERS[i + 1] if i + 1 < len(TIERS) else None


def progress(r: float) -> Progress:
    """Tier, next tier, points still needed and the 0..1 position within the tier."""
    i = _index(r)
    tier = TIERS[i]
    if i + 1 >= len(TIERS):
        return Progress(tier, None, 0.0, 1.0)
    nxt = TIERS[i + 1]
    low = nxt.floor - _LOWEST_TIER_WIDTH if i == 0 else tier.floor
    fraction = min(1.0, max(0.0, (r - low) / (nxt.floor - low)))
    return Progress(tier, nxt, nxt.floor - r, fraction)
