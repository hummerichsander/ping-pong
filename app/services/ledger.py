"""The ledger: replays every active match and rewrites all derived data. See docs/spec.md, section Ratings."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.domain import elo
from app.domain.awards import AwardTracker, MatchFacts
from app.models import Match, Player, PlayerAward, RatingChange
from app.timeutil import to_local


def rebuild(db: Session, settings: Settings) -> None:
    """Delete and rewrite rating changes, awards and the derived player columns from the active matches.

    Runs inside the caller's transaction and does not commit. Matches are replayed in (`played_at`, `id`)
    order; disputed and void matches are ignored. Every player is reset first, so a player whose matches
    all stopped counting goes back to the start values.
    """
    db.execute(delete(RatingChange))
    db.execute(delete(PlayerAward))

    players = {p.id: p for p in db.scalars(select(Player))}
    rating = {pid: elo.START for pid in players}
    played = dict.fromkeys(players, 0)
    wins = dict.fromkeys(players, 0)
    losses = dict.fromkeys(players, 0)
    streak = dict.fromkeys(players, 0)
    best = dict.fromkeys(players, 0)

    matches = db.scalars(
        select(Match)
        .where(Match.status == "active")
        .options(selectinload(Match.games))
        .order_by(Match.played_at, Match.id)
    )
    tracker = AwardTracker()
    rows: list[RatingChange | PlayerAward] = []

    for match in matches:
        w, lo = match.winner_id, match.loser_id
        games_w, games_l = match.games_for(w)
        d_w, d_lo = elo.deltas(rating[w], rating[lo], played[w], played[lo], games_w, games_l)
        delta = {w: d_w, lo: d_lo}
        before = {w: rating[w], lo: rating[lo]}
        k = {w: elo.k_factor(played[w]), lo: elo.k_factor(played[lo])}
        won = {w: True, lo: False}
        local = to_local(match.played_at, settings)

        for pid in (match.reporter_id, match.opponent_id):
            rows.append(
                RatingChange(
                    match_id=match.id,
                    player_id=pid,
                    rating_before=before[pid],
                    rating_after=before[pid] + delta[pid],
                    k=k[pid],
                    won=won[pid],
                    played_at=match.played_at,
                )
            )

        for pid, opp in ((match.reporter_id, match.opponent_id), (match.opponent_id, match.reporter_id)):
            own_is_reporter = pid == match.reporter_id
            facts = MatchFacts(
                player_id=pid,
                opponent_id=opp,
                won=won[pid],
                played_local=local,
                best_of=match.best_of,
                detailed=match.detailed,
                games=tuple(
                    (g.reporter_points, g.opponent_points)
                    if own_is_reporter
                    else (g.opponent_points, g.reporter_points)
                    for g in match.games
                )
                if match.detailed
                else (),
                rating_before=before[pid],
                opponent_rating_before=before[opp],
                rating_after=before[pid] + delta[pid],
            )
            rows.extend(
                PlayerAward(player_id=pid, code=code, match_id=match.id, earned_at=match.played_at)
                for code in tracker.observe(facts)
            )

        for pid in (w, lo):
            rating[pid] = before[pid] + delta[pid]
            played[pid] += 1
            if won[pid]:
                wins[pid] += 1
                streak[pid] = streak[pid] + 1 if streak[pid] > 0 else 1
                best[pid] = max(best[pid], streak[pid])
            else:
                losses[pid] += 1
                streak[pid] = streak[pid] - 1 if streak[pid] < 0 else -1

    for pid, player in players.items():
        player.rating = rating[pid]
        player.matches_played = played[pid]
        player.wins = wins[pid]
        player.losses = losses[pid]
        player.streak = streak[pid]
        player.best_streak = best[pid]

    db.add_all(rows)
    db.flush()
