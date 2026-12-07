"""Record a match, match detail and list, dispute and withdraw. See docs/spec.md, Matches."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.datastructures import FormData
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.domain import tiers
from app.domain.scores import GameScore, ScoreError, validate_detailed
from app.models import Player
from app.services import mail, queries
from app.services import matches as service
from app.timeutil import to_local, utcnow
from app.web.deps import CurrentUser, require_user

router = APIRouter(prefix="/matches", include_in_schema=False)

Db = Annotated[Session, Depends(get_db)]
User = Annotated[Player, Depends(require_user)]

FORMATS = (1, 3, 5)
DEFAULT_FORMAT = 5
MAX_GAMES = 5


class Incomplete(service.MatchError):
    """The entry isn't finished yet: the preview shows a hint, saving shows the same text as the error."""


@dataclass
class Entry:
    """What the record form sent: raw values, kept so the form can be shown again."""

    opponent_id: int | None = None
    best_of: int = DEFAULT_FORMAT
    quick: bool = False
    games: list[tuple[str, str]] = field(default_factory=lambda: [("", "")] * MAX_GAMES)
    quick_me: str = ""
    quick_opp: str = ""
    played_at: str = ""

    @classmethod
    def from_form(cls, form: FormData) -> "Entry":
        """Read the form; a malformed opponent or format is dropped here and refused later by the services."""
        opponent = str(form.get("opponent", "")).strip()
        best_of = str(form.get("best_of", "")).strip()
        return cls(
            opponent_id=int(opponent) if opponent.isdecimal() else None,
            best_of=int(best_of) if best_of.isdecimal() else DEFAULT_FORMAT,
            quick=form.get("quick") is not None,
            games=[
                (str(form.get(f"g{n}_me", "")).strip(), str(form.get(f"g{n}_opp", "")).strip())
                for n in range(1, MAX_GAMES + 1)
            ],
            quick_me=str(form.get("quick_me", "")).strip(),
            quick_opp=str(form.get("quick_opp", "")).strip(),
            played_at=str(form.get("played_at", "")).strip(),
        )

    def scores(self) -> tuple[list[tuple[int, int]] | None, tuple[int, int] | None]:
        """`(games, quick)` for `record_match`; raises `Incomplete` while something is missing.

        Rows beyond the format and empty rows at the end are ignored; a row with only one side filled in, or
        an empty row between two filled ones, is incomplete.
        """
        if self.quick:
            if not (self.quick_me and self.quick_opp):
                raise Incomplete("Enter the games won by both players")
            return None, (_number(self.quick_me), _number(self.quick_opp))
        rows = list(self.games[: min(self.best_of, MAX_GAMES)])
        while rows and rows[-1] == ("", ""):
            rows.pop()
        if not rows:
            raise Incomplete("Enter the points of each game to see the rating change")
        for n, (me, opp) in enumerate(rows, start=1):
            if not (me and opp):
                raise Incomplete(f"Fill in both scores of game {n}")
        return [(_number(me), _number(opp)) for me, opp in rows], None

    def played_local(self) -> datetime | None:
        """The date field as local wall time; empty means now."""
        if not self.played_at:
            return None
        try:
            return datetime.fromisoformat(self.played_at)
        except ValueError:
            raise service.MatchError("That date isn't valid") from None


def _number(text: str) -> int:
    if not text.isdecimal() or len(text) > 3:
        raise service.MatchError("Scores are whole numbers from 0 to 99")
    return int(text)


async def read_form(request: Request) -> FormData:
    """The submitted form; read in an async dependency so the endpoints themselves can stay synchronous."""
    return await request.form()


Form = Annotated[FormData, Depends(read_form)]


def _render(request: Request, template: str, /, status_code: int = 200, **context) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context, status_code=status_code)


def _redirect(request: Request, path: str) -> RedirectResponse:
    return RedirectResponse(request.scope.get("root_path", "") + path, status_code=303)


def _opponent(db: Session, user: Player, opponent_id: int | None) -> Player | None:
    """The chosen opponent if they can be played: not yourself, not a deleted account."""
    if opponent_id is None or opponent_id == user.id:
        return None
    player = db.get(Player, opponent_id)
    return None if player is None or player.is_deleted else player


def _form_context(db: Session, settings, user: Player, entry: Entry, error: str | None = None) -> dict:
    """Everything `matches/new.html` needs, for the first visit and for showing the form again."""
    local_now = to_local(utcnow(), settings).replace(second=0, microsecond=0, tzinfo=None)
    opponent = _opponent(db, user, entry.opponent_id)
    selected = opponent.id if opponent else None
    return {
        "entry": entry,
        "error": error,
        "opponents": queries.opponent_choices(db, user, "", selected),
        "selected": selected,
        "opponent": opponent,
        "formats": FORMATS,
        "game_numbers": range(1, MAX_GAMES + 1),
        "now_local": local_now.isoformat(timespec="minutes"),
        "min_local": (local_now - service.BACKDATE_LIMIT).isoformat(timespec="minutes"),
        "p": _preview_context(db, user, entry),
    }


def _preview_context(db: Session, user: Player, entry: Entry) -> dict:
    """The preview fragment's values: `hint` (not finished), `error` (can't be saved) or `result`."""
    opponent = _opponent(db, user, entry.opponent_id)
    try:
        if opponent is None:
            raise Incomplete("Pick your opponent to see the rating change")
        games, quick = entry.scores()
        if games is not None:
            try:
                result = validate_detailed(entry.best_of, [GameScore(a, b) for a, b in games])
            except ScoreError as err:
                raise service.MatchError(str(err)) from err
            quick = (result.games_a, result.games_b)
        change = service.preview(db, user, opponent, entry.best_of, *quick)
    except Incomplete as err:
        return {"hint": str(err)}
    except service.MatchError as err:
        return {"error": str(err)}
    return {
        "result": change,
        "opponent": opponent,
        "own_games": quick[0],
        "opp_games": quick[1],
        "you_win": quick[0] > quick[1],
        "reporter_note": _tier_note(change.reporter.tier_before, change.reporter.tier_after),
        "opponent_note": _tier_note(change.opponent.tier_before, change.opponent.tier_after),
    }


def _tier_note(before: tiers.Tier, after: tiers.Tier) -> tuple[str, str]:
    """`(kind, text)` for a tier change: `up` ("Promoted to X"), `down` or `same` ("stays X")."""
    if after.floor > before.floor:
        return "up", f"Promoted to {after.name}"
    if after.floor < before.floor:
        return "down", f"Drops to {after.name}"
    return "same", f"stays {after.name}"


@router.get("/new", response_class=HTMLResponse, name="record")
def record_form(request: Request, db: Db, user: User, opponent: int | None = None) -> HTMLResponse:
    """The record form; `?opponent=` picks someone in advance."""
    entry = Entry(opponent_id=opponent)
    return _render(request, "matches/new.html", **_form_context(db, request.app.state.settings, user, entry))


@router.get("/opponents", response_class=HTMLResponse, name="match_opponents")
def opponents(request: Request, db: Db, user: CurrentUser, q: str = "", opponent: int | None = None):
    """The opponent chips for a search text (htmx); the selected player stays in the list."""
    found = queries.opponent_choices(db, user, q, opponent)
    return _render(
        request, "matches/partials/opponents.html", opponents=found, selected=opponent, query=q.strip()
    )


@router.post("/preview", response_class=HTMLResponse, name="match_preview")
def preview(request: Request, db: Db, user: User, form: Form) -> HTMLResponse:
    """The live rating preview (htmx): both callouts and whether the match is decided, or a hint."""
    entry = Entry.from_form(form)
    return _render(request, "matches/partials/preview.html", p=_preview_context(db, user, entry))


@router.post("", response_class=HTMLResponse, name="match_create")
def create(request: Request, db: Db, user: User, form: Form, background: BackgroundTasks) -> Response:
    """Save the match, email the opponent and show the match; on an error show the form again (422)."""
    settings = request.app.state.settings
    entry = Entry.from_form(form)
    try:
        if entry.opponent_id is None:
            raise Incomplete("Pick your opponent")
        games, quick = entry.scores()
        match = service.record_match(
            db,
            settings,
            user,
            entry.opponent_id,
            entry.best_of,
            games=games,
            quick=quick,
            played_local=entry.played_local(),
        )
    except service.MatchError as err:
        context = _form_context(db, settings, user, entry, str(err))
        return _render(request, "matches/new.html", 422, **context)
    _email_opponent(request, db, match.id, background)
    return _redirect(request, f"/matches/{match.id}?new=1")


def _email_opponent(request: Request, db: Session, match_id: int, background: BackgroundTasks) -> None:
    """Queue the "match recorded" email to the opponent (sent after the response)."""
    state = request.app.state
    detail = queries.match_detail(db, match_id)
    if detail is None or not detail.match.opponent.email or detail.match.opponent.is_deleted:
        return
    match = detail.match
    reporter, opponent = match.reporter, match.opponent
    opp_games, own_games = match.games_for(opponent.id)
    change = detail.changes.get(opponent.id)
    body = state.templates.get_template("emails/match_recorded.txt").render(
        reporter=reporter,
        opponent=opponent,
        won=opp_games > own_games,
        games_won=opp_games,
        games_lost=own_games,
        games_text=_games_text(detail, opponent.id),
        rating=opponent.rating,
        change=(change.rating_after - change.rating_before) if change else None,
        url=_match_url(state.settings, match.id),
        hours=int(service.DISPUTE_WINDOW.total_seconds() // 3600),
        until=to_local(match.created_at + service.DISPUTE_WINDOW, state.settings),
    )
    subject = f"{reporter.display_name} recorded a match against you"
    background.add_task(mail.send_safely, state.mailer, opponent.email, subject, body)


def _match_url(settings, match_id: int) -> str:
    """The emailed link to a match: `BASE_URL` (with any sub-path) plus the match page."""
    return f"{settings.base_url.rstrip('/')}/matches/{match_id}"


def _games_text(detail: queries.MatchDetail, player_id: int) -> str:
    """The game scores from `player_id`'s side, e.g. `11–9, 8–11`; empty for a quick entry."""
    match = detail.match
    if not match.detailed:
        return ""
    mine_first = player_id == match.reporter_id
    return ", ".join(
        f"{g.reporter_points}–{g.opponent_points}"
        if mine_first
        else f"{g.opponent_points}–{g.reporter_points}"
        for g in match.games
    )


@router.get("", response_class=HTMLResponse, name="matches")
def match_list(request: Request, db: Db, user: CurrentUser, page: int = 1) -> HTMLResponse:
    """Every match, newest first, 30 to a page."""
    return _render(request, "matches/list.html", board=queries.match_page(db, page), active="matches")


def _detail_context(db: Session, user: Player | None, match_id: int, settings, **extra) -> dict:
    detail = queries.match_detail(db, match_id)
    if detail is None:
        raise HTTPException(status_code=404)
    match, now = detail.match, utcnow()
    sides = []
    for player in (detail.winner, detail.loser):
        change = detail.changes.get(player.id)
        before = tiers.tier_for(change.rating_before) if change else None
        after = tiers.tier_for(change.rating_after) if change else None
        note = None
        if before is not None and after is not None:
            note = _tier_note(before, after)
        sides.append({"player": player, "change": change, "note": note})
    is_player = user is not None and user.id in (match.reporter_id, match.opponent_id)
    deadline = match.created_at + service.DISPUTE_WINDOW
    return {
        "detail": detail,
        "match": match,
        "sides": sides,
        "can_withdraw": user is not None and service.can_withdraw(match, user, now),
        "can_dispute": user is not None and service.can_dispute(match, user, now),
        "may_sign_in_to_act": user is None and match.status == "active" and now <= deadline,
        "deadline": deadline,
        "show_reason": is_player
        or (user is not None and user.email and user.email.lower() in settings.admin_emails),
        "next_path": f"/matches/{match_id}",
        "dispute_max": service.MAX_REASON,
        **extra,
    }


@router.get("/{match_id}", response_class=HTMLResponse, name="match_detail")
def detail(request: Request, db: Db, user: CurrentUser, match_id: int, new: int = 0) -> HTMLResponse:
    """A match: result, games, rating changes and, while allowed, withdraw or dispute."""
    context = _detail_context(db, user, match_id, request.app.state.settings, new=bool(new))
    return _render(request, "matches/detail.html", **context)


@router.post("/{match_id}/withdraw", response_class=HTMLResponse, name="match_withdraw")
def withdraw(request: Request, db: Db, user: User, match_id: int) -> Response:
    """Withdraw a match (the reporter, within 48 hours)."""
    settings = request.app.state.settings
    match = _load(db, match_id)
    try:
        service.withdraw(db, settings, match, user)
    except service.MatchError as err:
        context = _detail_context(db, user, match_id, settings, error=str(err))
        return _render(request, "matches/detail.html", 422, **context)
    return _redirect(request, f"/matches/{match_id}")


@router.post("/{match_id}/dispute", response_class=HTMLResponse, name="match_dispute")
def dispute(
    request: Request, db: Db, user: User, form: Form, match_id: int, background: BackgroundTasks
) -> Response:
    """Dispute a match (the opponent, within 48 hours) and email every admin."""
    state = request.app.state
    match = _load(db, match_id)
    reason = str(form.get("reason", ""))
    try:
        service.dispute(db, state.settings, match, user, reason)
    except service.MatchError as err:
        context = _detail_context(db, user, match_id, state.settings, error=str(err), reason=reason)
        return _render(request, "matches/detail.html", 422, **context)
    body = state.templates.get_template("emails/dispute.txt").render(
        opponent=user,
        reporter=match.reporter,
        reason=match.dispute_reason,
        url=_match_url(state.settings, match.id),
    )
    subject = f"Disputed match: {match.reporter.display_name} vs {user.display_name}"
    for admin_email in state.settings.admin_emails:
        background.add_task(mail.send_safely, state.mailer, admin_email, subject, body)
    return _redirect(request, f"/matches/{match_id}")


def _load(db: Session, match_id: int):
    match = queries.match_detail(db, match_id)
    if match is None:
        raise HTTPException(status_code=404)
    return match.match
