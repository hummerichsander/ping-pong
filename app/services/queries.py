"""Read-only queries behind Home and the leaderboard, all computed from the replayed ledger tables."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.domain import elo, semesters, tiers
from app.domain.awards import AWARDS, Award
from app.domain.semesters import Semester
from app.domain.tiers import TIERS, Progress, Tier
from app.models import Game, Match, Player, PlayerAward, RatingChange
from app.timeutil import to_local, utcnow

VIEWS = ("all", "semester")
UPSET_GAP = 100.0
WEEK = timedelta(days=7)
_AWARDS_BY_CODE = {award.code: award for award in AWARDS}


@dataclass(frozen=True)
class LeaderRow:
    """One line of the leaderboard.

    `change` is the 7-day change in the all-time view and the semester gain in the semester view; `matches`,
    `wins` and `losses` are the player's totals, or the semester's in the semester view. `rank` is `None` for
    a visiting researcher.
    """

    rank: int | None
    player: Player
    tier: Tier
    rating: float
    change: float
    form: list[float]
    matches: int
    wins: int
    losses: int
    streak: int

    @property
    def to_rank(self) -> int:
        """Counted matches still missing before the player gets a rank (0 once ranked)."""
        return max(0, elo.PROVISIONAL_MATCHES - self.player.matches_played)


@dataclass(frozen=True)
class LadderRow:
    """One tier of the ladder with the players who currently sit in it."""

    tier: Tier
    label: str
    players: list[Player]


@dataclass(frozen=True)
class Board:
    """The leaderboard for one view: ranked rows, visiting researchers and the tier ladder."""

    view: str
    semester: Semester
    ranked: list[LeaderRow]
    visiting: list[LeaderRow]
    ladder: list[LadderRow]


@dataclass(frozen=True)
class PodiumEntry:
    """One of the top players on Home."""

    rank: int
    player: Player
    tier: Tier
    rating: float


@dataclass(frozen=True)
class MatchLine:
    """A counted match as shown on Home: winner first, with the rating changes of both players."""

    match_id: int
    winner: Player
    loser: Player
    games_won: int
    games_lost: int
    games_text: str
    played_at: datetime
    upset: bool
    winner_change: float | None
    loser_change: float | None


@dataclass(frozen=True)
class AwardLine:
    """An award a player unlocked recently."""

    award: Award
    player: Player
    earned_at: datetime


@dataclass(frozen=True)
class Counters:
    """The "This semester so far" numbers. `points` only counts detailed matches."""

    semester: Semester
    matches: int
    players: int
    points: int
    awards: int
    award_kinds: int
    matches_this_week: int
    waiting: int
    longest_game: str | None


@dataclass(frozen=True)
class RankCard:
    """A signed-in player's standing. `rank` is `None` while the player is still provisional."""

    player: Player
    rank: int | None
    tier: Tier
    progress: Progress
    change: float
    to_rank: int


def current_semester(settings: Settings, now: datetime | None = None) -> Semester:
    """The semester of `now` (default: today in `TIMEZONE`)."""
    today = to_local(now or utcnow(), settings).date()
    return semesters.semester_for(today, settings.summer_start, settings.winter_start)


def _bounds(settings: Settings, semester: Semester) -> tuple[datetime, datetime]:
    return semesters.utc_bounds(semester, settings.tzinfo)


def _gains(db: Session, since: datetime, until: datetime | None = None) -> dict[int, float]:
    """Sum of rating changes per player for matches played in `[since, until)`."""
    stmt = (
        select(RatingChange.player_id, func.sum(RatingChange.rating_after - RatingChange.rating_before))
        .where(RatingChange.played_at >= since)
        .group_by(RatingChange.player_id)
    )
    if until is not None:
        stmt = stmt.where(RatingChange.played_at < until)
    return {pid: float(total or 0.0) for pid, total in db.execute(stmt)}


def form_points(db: Session, player_ids: list[int], n: int = 10) -> dict[int, list[float]]:
    """The last `n` rating points of each player, oldest first, in one query.

    A player with fewer than `n` counted matches also gets the rating before the first one, so the line starts
    at the beginning of the history. A player without matches gets an empty list.
    """
    result: dict[int, list[float]] = {pid: [] for pid in player_ids}
    if not player_ids:
        return result
    newest = func.row_number().over(
        partition_by=RatingChange.player_id,
        order_by=(RatingChange.played_at.desc(), RatingChange.match_id.desc()),
    )
    ranked = (
        select(
            RatingChange.player_id.label("player_id"),
            RatingChange.rating_before.label("before"),
            RatingChange.rating_after.label("after"),
            newest.label("n"),
        )
        .where(RatingChange.player_id.in_(player_ids))
        .subquery()
    )
    rows = db.execute(
        select(ranked.c.player_id, ranked.c.before, ranked.c.after)
        .where(ranked.c.n <= n)
        .order_by(ranked.c.player_id, ranked.c.n.desc())
    ).all()
    for pid, before, after in rows:
        points = result[pid]
        if not points and n > 1:
            points.append(before)
        points.append(after)
    for pid, points in result.items():
        if len(points) > n:
            result[pid] = points[1:]
    return result


def _ladder(players: list[Player]) -> list[LadderRow]:
    """Every tier from the top, with the players whose rating is in it."""
    rows = []
    for index in range(len(TIERS) - 1, -1, -1):
        tier = TIERS[index]
        if index == 0:
            label = f"< {TIERS[1].floor:.0f}"
        elif index == len(TIERS) - 1:
            label = f"{tier.floor:.0f}+"
        else:
            label = f"{tier.floor:.0f}"
        members = [p for p in players if tiers.tier_for(p.rating) is tier]
        members.sort(key=lambda p: (-p.rating, p.name_key))
        rows.append(LadderRow(tier, label, members))
    return rows


def _live_players(db: Session) -> list[Player]:
    return list(db.scalars(select(Player).where(Player.deleted_at.is_(None))))


def _ranked_players(players: list[Player]) -> list[Player]:
    ranked = [p for p in players if p.matches_played >= elo.PROVISIONAL_MATCHES]
    return sorted(ranked, key=lambda p: (-p.rating, p.name_key))


def leaderboard(db: Session, settings: Settings, view: str = "all", now: datetime | None = None) -> Board:
    """The leaderboard of `view` (`all` or `semester`).

    All time: players with at least 5 counted matches are ranked by rating; everyone else is a visiting
    researcher. Semester: everyone with a counted match in the current semester is ranked by the rating they
    gained in it (ties by rating); visiting researchers are the players with fewer than 5 matches overall who
    haven't played in it. Deleted players are left out.
    """
    if view not in VIEWS:
        raise ValueError(f"unknown view {view!r}")
    now = now or utcnow()
    semester = current_semester(settings, now)
    players = _live_players(db)

    if view == "all":
        gain = _gains(db, now - WEEK)
        ranked_players = _ranked_players(players)
        visiting_players = sorted(
            (p for p in players if p.matches_played < elo.PROVISIONAL_MATCHES),
            key=lambda p: (-p.matches_played, p.name_key),
        )
        stats = None
    else:
        start, end = _bounds(settings, semester)
        gain = _gains(db, start, end)
        won = func.sum(case((RatingChange.won, 1), else_=0))
        stats = {
            pid: (int(played), int(wins or 0))
            for pid, played, wins in db.execute(
                select(RatingChange.player_id, func.count(), won)
                .where(RatingChange.played_at >= start, RatingChange.played_at < end)
                .group_by(RatingChange.player_id)
            )
        }
        active = [p for p in players if p.id in stats]
        ranked_players = sorted(active, key=lambda p: (-gain.get(p.id, 0.0), -p.rating, p.name_key))
        visiting_players = sorted(
            (p for p in players if p.id not in stats and p.matches_played < elo.PROVISIONAL_MATCHES),
            key=lambda p: (-p.matches_played, p.name_key),
        )

    form = form_points(db, [p.id for p in ranked_players + visiting_players])

    def row(player: Player, rank: int | None) -> LeaderRow:
        if stats is None:
            played, wins, losses = player.matches_played, player.wins, player.losses
        else:
            played, wins = stats.get(player.id, (0, 0))
            losses = played - wins
        return LeaderRow(
            rank=rank,
            player=player,
            tier=tiers.tier_for(player.rating),
            rating=player.rating,
            change=gain.get(player.id, 0.0),
            form=form[player.id],
            matches=played,
            wins=wins,
            losses=losses,
            streak=player.streak,
        )

    return Board(
        view=view,
        semester=semester,
        ranked=[row(p, i) for i, p in enumerate(ranked_players, start=1)],
        visiting=[row(p, None) for p in visiting_players],
        ladder=_ladder(players),
    )


def podium(db: Session, n: int = 6) -> list[PodiumEntry]:
    """The top `n` ranked players by rating, best first."""
    ranked = _ranked_players(_live_players(db))[:n]
    return [PodiumEntry(i, p, tiers.tier_for(p.rating), p.rating) for i, p in enumerate(ranked, start=1)]


def latest_matches(db: Session, n: int = 4) -> list[MatchLine]:
    """The `n` most recently played counted matches, newest first."""
    matches = db.scalars(
        select(Match)
        .where(Match.status == "active")
        .options(selectinload(Match.games), selectinload(Match.reporter), selectinload(Match.opponent))
        .order_by(Match.played_at.desc(), Match.id.desc())
        .limit(n)
    ).all()
    changes: dict[tuple[int, int], RatingChange] = {
        (c.match_id, c.player_id): c
        for c in db.scalars(select(RatingChange).where(RatingChange.match_id.in_([m.id for m in matches])))
    }
    lines = []
    for match in matches:
        winner_is_reporter = match.winner_id == match.reporter_id
        winner, loser = (
            (match.reporter, match.opponent) if winner_is_reporter else (match.opponent, match.reporter)
        )
        won, lost = match.games_for(winner.id)
        games = [(g.reporter_points, g.opponent_points) for g in match.games] if match.detailed else []
        games_text = " ".join(f"{a}–{b}" if winner_is_reporter else f"{b}–{a}" for a, b in games)
        cw, cl = changes.get((match.id, winner.id)), changes.get((match.id, loser.id))
        lines.append(
            MatchLine(
                match_id=match.id,
                winner=winner,
                loser=loser,
                games_won=won,
                games_lost=lost,
                games_text=games_text,
                played_at=match.played_at,
                upset=bool(cw and cl and cl.rating_before - cw.rating_before >= UPSET_GAP),
                winner_change=cw.rating_after - cw.rating_before if cw else None,
                loser_change=cl.rating_after - cl.rating_before if cl else None,
            )
        )
    return lines


def recent_awards(db: Session, n: int = 3) -> list[AwardLine]:
    """The `n` awards unlocked most recently (by the match that earned them)."""
    rows = db.scalars(
        select(PlayerAward).order_by(PlayerAward.earned_at.desc(), PlayerAward.id.desc()).limit(n)
    ).all()
    players = {p.id: p for p in db.scalars(select(Player).where(Player.id.in_({r.player_id for r in rows})))}
    return [
        AwardLine(_AWARDS_BY_CODE[r.code], players[r.player_id], r.earned_at)
        for r in rows
        if r.code in _AWARDS_BY_CODE
    ]


def semester_counters(db: Session, settings: Settings, now: datetime | None = None) -> Counters:
    """The Home counters for the current semester: matches, active players, points, awards unlocked."""
    now = now or utcnow()
    semester = current_semester(settings, now)
    start, end = _bounds(settings, semester)
    in_semester = (Match.status == "active", Match.played_at >= start, Match.played_at < end)

    matches = db.scalar(select(func.count()).select_from(Match).where(*in_semester)) or 0
    this_week = (
        db.scalar(
            select(func.count())
            .select_from(Match)
            .where(Match.status == "active", Match.played_at >= now - WEEK)
        )
        or 0
    )
    players = (
        db.scalar(
            select(func.count(func.distinct(RatingChange.player_id))).where(
                RatingChange.played_at >= start, RatingChange.played_at < end
            )
        )
        or 0
    )
    total = Game.reporter_points + Game.opponent_points
    points = (
        db.scalar(select(func.coalesce(func.sum(total), 0)).select_from(Game).join(Match).where(*in_semester))
        or 0
    )
    longest = db.execute(
        select(Game.reporter_points, Game.opponent_points)
        .join(Match)
        .where(*in_semester)
        .order_by(total.desc(), Game.id)
        .limit(1)
    ).first()
    awards = (
        db.scalar(
            select(func.count())
            .select_from(PlayerAward)
            .where(PlayerAward.earned_at >= start, PlayerAward.earned_at < end)
        )
        or 0
    )
    waiting = (
        db.scalar(
            select(func.count())
            .select_from(Player)
            .where(Player.deleted_at.is_(None), Player.matches_played == 0)
        )
        or 0
    )
    return Counters(
        semester=semester,
        matches=matches,
        players=players,
        points=points,
        awards=awards,
        award_kinds=len(AWARDS),
        matches_this_week=this_week,
        waiting=waiting,
        longest_game=f"{max(longest)}–{min(longest)}" if longest else None,
    )


def rank_card(db: Session, settings: Settings, player: Player, now: datetime | None = None) -> RankCard:
    """Where `player` stands: rank (once ranked), tier, progress to the next tier, and the 7-day change."""
    now = now or utcnow()
    ranked = _ranked_players(_live_players(db))
    rank = next((i for i, p in enumerate(ranked, start=1) if p.id == player.id), None)
    change = _gains(db, now - WEEK).get(player.id, 0.0)
    progress = tiers.progress(player.rating)
    return RankCard(
        player=player,
        rank=rank,
        tier=progress.tier,
        progress=progress,
        change=change,
        to_rank=max(0, elo.PROVISIONAL_MATCHES - player.matches_played),
    )


# --- Record match, match detail and the match list ---------------------------------------------------------

MATCHES_PER_PAGE = 30
OPPONENT_CHOICES = 12


@dataclass(frozen=True)
class MatchRow:
    """One line of the match list: the match, winner first, with the games as text (empty if quick)."""

    match: Match
    winner: Player
    loser: Player
    games_won: int
    games_lost: int
    games_text: str


@dataclass(frozen=True)
class MatchPage:
    """One page of the match list, newest first. `page` is 1-based and already clamped to `1..pages`."""

    rows: list[MatchRow]
    page: int
    pages: int
    total: int


@dataclass(frozen=True)
class MatchDetail:
    """A match with its winner and loser and the rating changes of the replay (none unless it counts)."""

    match: Match
    winner: Player
    loser: Player
    changes: dict[int, RatingChange]


def _match_row(match: Match) -> MatchRow:
    winner_is_reporter = match.winner_id == match.reporter_id
    winner, loser = (
        (match.reporter, match.opponent) if winner_is_reporter else (match.opponent, match.reporter)
    )
    won, lost = match.games_for(winner.id)
    games_text = ""
    if match.detailed:
        games_text = " ".join(
            f"{g.reporter_points}–{g.opponent_points}"
            if winner_is_reporter
            else f"{g.opponent_points}–{g.reporter_points}"
            for g in match.games
        )
    return MatchRow(match, winner, loser, won, lost, games_text)


def match_page(db: Session, page: int = 1, per_page: int = MATCHES_PER_PAGE) -> MatchPage:
    """All matches of every status, newest first (`played_at`, then id), `per_page` to a page."""
    total = db.scalar(select(func.count()).select_from(Match)) or 0
    pages = max(1, -(-total // per_page))
    page = min(max(page, 1), pages)
    matches = db.scalars(
        select(Match)
        .options(selectinload(Match.games), selectinload(Match.reporter), selectinload(Match.opponent))
        .order_by(Match.played_at.desc(), Match.id.desc())
        .limit(per_page)
        .offset((page - 1) * per_page)
    ).all()
    return MatchPage([_match_row(m) for m in matches], page, pages, total)


def match_detail(db: Session, match_id: int) -> MatchDetail | None:
    """A match with its rating changes, or `None` if there is no such match."""
    match = db.scalar(
        select(Match)
        .where(Match.id == match_id)
        .options(selectinload(Match.games), selectinload(Match.reporter), selectinload(Match.opponent))
    )
    if match is None:
        return None
    row = _match_row(match)
    changes = {
        c.player_id: c for c in db.scalars(select(RatingChange).where(RatingChange.match_id == match_id))
    }
    return MatchDetail(match, row.winner, row.loser, changes)


def recent_opponents(db: Session, player: Player, n: int = OPPONENT_CHOICES) -> list[Player]:
    """The live players `player` played most recently (either role), newest first; void ones are skipped."""
    rows = db.execute(
        select(Match.reporter_id, Match.opponent_id)
        .where(
            Match.status != "void",
            (Match.reporter_id == player.id) | (Match.opponent_id == player.id),
        )
        .order_by(Match.played_at.desc(), Match.id.desc())
    )
    ids: list[int] = []
    for reporter_id, opponent_id in rows:
        other = opponent_id if reporter_id == player.id else reporter_id
        if other not in ids:
            ids.append(other)
    if not ids:
        return []
    live = {
        p.id: p for p in db.scalars(select(Player).where(Player.id.in_(ids), Player.deleted_at.is_(None)))
    }
    return [live[i] for i in ids if i in live][:n]


def opponent_choices(
    db: Session, player: Player | None, q: str = "", selected_id: int | None = None, n: int = OPPONENT_CHOICES
) -> list[Player]:
    """Players that can be picked as an opponent, never `player` or a deleted account.

    Without a search text: recent opponents first, then the best rated players. With one: names containing it
    (ignoring case), best rated first. The selected player, if still valid, always comes first.
    """
    q = q.strip().lower()
    live = select(Player).where(Player.deleted_at.is_(None))
    if player is not None:
        live = live.where(Player.id != player.id)
    chosen: list[Player] = []
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        chosen = list(
            db.scalars(
                live.where(Player.name_key.like(f"%{escaped}%", escape="\\"))
                .order_by(Player.rating.desc(), Player.name_key)
                .limit(n)
            )
        )
    else:
        if player is not None:
            chosen = recent_opponents(db, player, n)
        rest = db.scalars(live.order_by(Player.rating.desc(), Player.name_key).limit(n + len(chosen)))
        chosen += [p for p in rest if p.id not in {c.id for c in chosen}]
        chosen = chosen[:n]
    if selected_id is not None and selected_id not in {p.id for p in chosen}:
        picked = db.scalar(live.where(Player.id == selected_id))
        if picked is not None:
            chosen.insert(0, picked)
    elif selected_id is not None:
        chosen.sort(key=lambda p: p.id != selected_id)
    return chosen
