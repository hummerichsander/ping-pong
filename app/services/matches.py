"""Match writes, the permission checks around them, and the live rating preview. See docs/spec.md, Matches."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.config import Settings
from app.db import write
from app.domain import elo, tiers
from app.domain.scores import GameScore, ScoreError, validate_detailed, validate_quick
from app.models import Game, Match, Player
from app.services import ledger
from app.services.auth import is_admin
from app.timeutil import from_local, utcnow

DISPUTE_WINDOW = timedelta(hours=48)
BACKDATE_LIMIT = timedelta(days=7)
MAX_REASON = 500


class MatchError(ValueError):
    """A refused match action; the message is meant for the person who asked."""


@dataclass(frozen=True)
class SidePreview:
    """One player's rating and tier before and after a match that hasn't been saved yet."""

    before: float
    after: float
    tier_before: tiers.Tier
    tier_after: tiers.Tier

    @property
    def delta(self) -> float:
        """Rating change."""
        return self.after - self.before


@dataclass(frozen=True)
class Preview:
    """What saving a match would do to the cached ratings."""

    reporter: SidePreview
    opponent: SidePreview


@dataclass(frozen=True)
class _Score:
    reporter_games: int
    opponent_games: int
    games: list[GameScore] | None  # None for a quick entry


def decided_by_admin(match: Match) -> bool:
    """Whether an admin has set the status of `match` or corrected it, which ends dispute and withdrawal.

    Read from the stored `admin_decided` flag, which `admin_set_status` and `admin_correct` set. It can't be
    inferred from `status_changed_by_id`: a merge can move an admin's decision onto a party of the match.
    """
    return match.admin_decided


def can_withdraw(match: Match, player: Player, now: datetime) -> bool:
    """Whether `player` may withdraw `match` at `now`.

    The reporter, within 48 h of saving, if the match isn't void and no admin has decided it.
    """
    return (
        player.id == match.reporter_id
        and match.status in ("active", "disputed")
        and not decided_by_admin(match)
        and now - match.created_at <= DISPUTE_WINDOW
    )


def can_dispute(match: Match, player: Player, now: datetime) -> bool:
    """Whether `player` may dispute `match` at `now`.

    The opponent, within 48 h of saving, if the match is active and no admin has decided it.
    """
    return (
        player.id == match.opponent_id
        and match.status == "active"
        and not decided_by_admin(match)
        and now - match.created_at <= DISPUTE_WINDOW
    )


def preview(
    db: Session, reporter: Player, opponent: Player, best_of: int, own_games: int, opp_games: int
) -> Preview:
    """Ratings and tiers of both players before and after a match, from their cached ratings.

    `own_games` are the reporter's games won, `opp_games` the opponent's. Reads nothing from `db` and writes
    nothing; the session is part of the signature like every other service. A back-dated match can end up
    with different numbers after the replay.
    """
    if reporter.id == opponent.id:
        raise MatchError("You can't play against yourself")
    try:
        validate_quick(best_of, own_games, opp_games)
    except ScoreError as err:
        raise MatchError(str(err)) from err
    reporter_wins = own_games > opp_games
    winner, loser = (reporter, opponent) if reporter_wins else (opponent, reporter)
    games_w, games_l = max(own_games, opp_games), min(own_games, opp_games)
    d_w, d_l = elo.deltas(
        winner.rating, loser.rating, winner.matches_played, loser.matches_played, games_w, games_l
    )
    delta = {winner.id: d_w, loser.id: d_l}

    def side(player: Player) -> SidePreview:
        after = player.rating + delta[player.id]
        return SidePreview(player.rating, after, tiers.tier_for(player.rating), tiers.tier_for(after))

    return Preview(reporter=side(reporter), opponent=side(opponent))


def record_match(
    db: Session,
    settings: Settings,
    reporter: Player,
    opponent_id: int,
    best_of: int,
    *,
    games: Sequence[tuple[int, int]] | None = None,
    quick: tuple[int, int] | None = None,
    played_local: datetime | None = None,
) -> Match:
    """Save a singles match of `reporter` against `opponent_id` and rebuild the ledger.

    Give either `games` (points per game as `(reporter, opponent)`) or `quick` (games won as
    `(reporter, opponent)`). `played_local` is local wall time (or aware); the default is now. It may be up to
    7 days back and never in the future. Raises `MatchError` with a message for the user otherwise.
    """
    score = _score(best_of, games, quick)
    now = utcnow()
    played_at = _played_at(settings, played_local, now, limited=True)
    with write(db):
        if reporter.is_deleted:
            raise MatchError("This account was deleted")
        if opponent_id == reporter.id:
            raise MatchError("You can't play against yourself")
        opponent = db.get(Player, opponent_id)
        if opponent is None or opponent.is_deleted:
            raise MatchError("That player doesn't exist")
        match = Match(
            reporter_id=reporter.id,
            opponent_id=opponent.id,
            best_of=best_of,
            played_at=played_at,
            created_at=now,
            status="active",
        )
        _apply_score(match, score)
        db.add(match)
        db.flush()
        ledger.rebuild(db, settings)
    return match


def withdraw(db: Session, settings: Settings, match: Match, actor: Player) -> None:
    """Void `match`.

    Only the reporter, within 48 h of saving it, from `active` or `disputed`, while no admin has decided it.
    """
    with write(db):
        db.refresh(match)
        now = utcnow()
        if actor.id != match.reporter_id:
            raise MatchError("Only the player who entered a match can withdraw it")
        if match.status not in ("active", "disputed"):
            raise MatchError("This match was already withdrawn")
        if decided_by_admin(match):
            raise MatchError("An admin has decided this match; it can't be withdrawn any more")
        if not can_withdraw(match, actor, now):
            raise MatchError("A match can only be withdrawn within 48 hours of saving it")
        _set_status(match, "void", actor, now)
        ledger.rebuild(db, settings)


def dispute(db: Session, settings: Settings, match: Match, actor: Player, reason: str) -> None:
    """Mark `match` as `disputed`, so it stops counting until an admin decides.

    Only the opponent, within 48 h of saving, from `active`, and only while no admin has decided it. The
    reason has 1 to 500 characters (trimmed).
    """
    reason = reason.strip()
    if not reason:
        raise MatchError("Say why you dispute this match")
    if len(reason) > MAX_REASON:
        raise MatchError(f"Keep the reason under {MAX_REASON} characters")
    with write(db):
        db.refresh(match)
        now = utcnow()
        if actor.id != match.opponent_id:
            raise MatchError("Only the opponent can dispute a match")
        if match.status != "active":
            raise MatchError("Only a match that counts can be disputed")
        if decided_by_admin(match):
            raise MatchError("An admin has decided this match; it can't be disputed again")
        if not can_dispute(match, actor, now):
            raise MatchError("A match can only be disputed within 48 hours of saving it")
        match.dispute_reason = reason
        _set_status(match, "disputed", actor, now)
        ledger.rebuild(db, settings)


def mark_seen(db: Session, match: Match, player: Player) -> bool:
    """Record that the opponent has opened `match` (`opponent_seen_at`); only their first visit counts.

    Returns True if this call set it; False for anyone else (reporter, stranger) and for a repeat visit.
    """
    if player.id != match.opponent_id or match.opponent_seen_at is not None:
        return False
    with write(db):
        db.refresh(match)
        if match.opponent_seen_at is not None:
            return False
        match.opponent_seen_at = utcnow()
    return True


def admin_set_status(db: Session, settings: Settings, match: Match, admin: Player, status: str) -> None:
    """Admin decision: set a disputed match back to `active`, or `void` any match that isn't void yet."""
    if status not in ("active", "void"):
        raise MatchError("An admin can set a match to active or void")
    with write(db):
        _require_admin(admin)
        db.refresh(match)
        if status == "active" and match.status != "disputed":
            raise MatchError("Only a disputed match can be set back to active")
        if status == "void" and match.status == "void":
            raise MatchError("This match is already void")
        _set_status(match, status, admin, utcnow())
        match.admin_decided = True
        ledger.rebuild(db, settings)


def admin_correct(
    db: Session,
    settings: Settings,
    match: Match,
    admin: Player,
    best_of: int,
    *,
    games: Sequence[tuple[int, int]] | None = None,
    quick: tuple[int, int] | None = None,
    played_local: datetime | None = None,
) -> None:
    """Admin correction of the format, scores and date of any match, whatever its status.

    Arguments as for `record_match`, except that there is no 7-day limit; the date still can't be in the
    future. Without `played_local` the date stays. Reporter, opponent and status are not changed, but the
    correction is recorded as the admin's decision (`admin_decided`, plus `status_changed_at` and
    `status_changed_by_id`), so neither player can dispute or withdraw the match afterwards.
    """
    score = _score(best_of, games, quick)
    with write(db):
        _require_admin(admin)
        db.refresh(match)
        now = utcnow()
        if played_local is not None:
            match.played_at = _played_at(settings, played_local, now, limited=False)
        match.best_of = best_of
        match.games.clear()
        db.flush()  # the old rows must go before rows with the same numbers are inserted
        _apply_score(match, score)
        match.status_changed_at = now
        match.status_changed_by_id = admin.id
        match.admin_decided = True
        ledger.rebuild(db, settings)


def games_won(best_of: int, games: Sequence[tuple[int, int]]) -> tuple[int, int]:
    """Games won `(reporter, opponent)` from points per game; raises `MatchError` on invalid scores."""
    score = _score(best_of, games, None)
    return score.reporter_games, score.opponent_games


def _score(best_of: int, games: Sequence[tuple[int, int]] | None, quick: tuple[int, int] | None) -> _Score:
    """Validate scores entered per game or as games won; exactly one of the two must be given."""
    if (games is None) == (quick is None):
        raise MatchError("Enter either the games or the games won")
    try:
        if games is not None:
            scores = [GameScore(a, b) for a, b in games]
            result = validate_detailed(best_of, scores)
            return _Score(result.games_a, result.games_b, scores)
        result = validate_quick(best_of, *quick)
    except ScoreError as err:
        raise MatchError(str(err)) from err
    return _Score(result.games_a, result.games_b, None)


def _apply_score(match: Match, score: _Score) -> None:
    match.reporter_games = score.reporter_games
    match.opponent_games = score.opponent_games
    match.detailed = score.games is not None
    if score.games is not None:
        match.games.extend(
            Game(number=i, reporter_points=g.a, opponent_points=g.b)
            for i, g in enumerate(score.games, start=1)
        )


def _played_at(
    settings: Settings, played_local: datetime | None, now: datetime, *, limited: bool
) -> datetime:
    """Local date as UTC (default `now`); refuses the future and, if `limited`, more than 7 days back."""
    if played_local is None:
        return now
    played_at = from_local(played_local, settings)
    if played_at > now:
        raise MatchError("A match can't be in the future")
    if limited and played_at < now - BACKDATE_LIMIT:
        raise MatchError("A match can be entered up to 7 days after it was played")
    return played_at


def _set_status(match: Match, status: str, actor: Player, now: datetime) -> None:
    match.status = status
    match.status_changed_at = now
    match.status_changed_by_id = actor.id


def _require_admin(player: Player) -> None:
    if not is_admin(player):
        raise MatchError("Only admins can do this")
