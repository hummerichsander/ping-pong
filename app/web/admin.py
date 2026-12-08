"""Admin page: decide disputes, void or correct matches, merge players.

Every route answers 404 to anyone who isn't an admin. See docs/spec.md, Matches and Players.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Match, Player
from app.services import admin as service
from app.services import auth, qr, queries
from app.services import matches as matches_service
from app.timeutil import to_local
from app.web.deps import form_id, require_admin
from app.web.matches import FORMATS, MAX_GAMES, Entry, Form

router = APIRouter(prefix="/admin", include_in_schema=False, dependencies=[Depends(require_admin)])

Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[Player, Depends(require_admin)]


def _render(request: Request, template: str, /, status_code: int = 200, **context) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context, status_code=status_code)


def _redirect(request: Request, path: str) -> RedirectResponse:
    return RedirectResponse(request.scope.get("root_path", "") + path, status_code=303)


def _disputed(db: Session) -> list[Match]:
    return list(
        db.scalars(
            select(Match)
            .where(Match.status == "disputed")
            .options(selectinload(Match.reporter), selectinload(Match.opponent))
            .order_by(Match.status_changed_at, Match.id)
        )
    )


def _index(request: Request, db: Session, page: int = 1, status_code: int = 200, **extra) -> HTMLResponse:
    """The admin page: disputed matches, the poster, reset links, admins, one page of all matches, merge."""
    players = service.live_players(db)
    return _render(
        request,
        "admin/index.html",
        status_code,
        disputed=_disputed(db),
        board=queries.match_page(db, page),
        players=players,
        admins=[p for p in players if p.is_admin],
        env_admin_id=next((p.id for p in players if auth.is_env_admin(request.app.state.settings, p)), None),
        **extra,
    )


def _player(db: Session, value: object) -> Player | None:
    """The player whose id a form field holds, or None for anything else (see `form_id`)."""
    player_id = form_id(value)
    return None if player_id is None else db.get(Player, player_id)


def _live_player(db: Session, value: object) -> Player | None:
    """Like `_player`, but None for a deleted player too."""
    player = _player(db, value)
    return None if player is None or player.is_deleted else player


def _load(db: Session, match_id: int) -> Match:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404)
    return match


def _local_minute(request: Request, dt) -> str:
    """A naive UTC datetime as local wall time to the minute, the way `datetime-local` wants it."""
    local = to_local(dt, request.app.state.settings).replace(second=0, microsecond=0, tzinfo=None)
    return local.isoformat(timespec="minutes")


@router.get("", response_class=HTMLResponse, name="admin")
def index(
    request: Request,
    db: Db,
    admin: Admin,
    page: int = 1,
    renewed: int = 0,
    granted: str = "",
    revoked: str = "",
    merged: str = "",
) -> HTMLResponse:
    """Disputed matches, poster, reset links, admins, all matches with void and edit, the merge form.

    `renewed`, `granted`, `revoked` and `merged` come from the redirects of the admin forms and show their
    confirmation; an id that is unknown or belongs to a deleted player shows nothing.
    """
    flashes = (
        [{"kind": "success", "text": "New poster link made. The old poster has stopped working."}]
        if renewed
        else []
    )
    extra: dict[str, str] = {}
    for value, verb in ((granted, "is now an admin"), (revoked, "is no longer an admin")):
        player = _live_player(db, value)
        if player is not None:
            extra["admins_done"] = f"{player.display_name} {verb}."
    kept = _live_player(db, merged)
    return _index(request, db, page, flashes=flashes, merged=kept.display_name if kept else None, **extra)


@router.get("/poster", response_class=HTMLResponse, name="admin_poster")
def poster(request: Request, db: Db, admin: Admin) -> HTMLResponse:
    """The printable table poster: one large QR code of the poster's join link."""
    link = auth.join_url(request.app.state.settings, auth.poster_token(db, admin))
    return _render(request, "admin/poster.html", link=link, qr=qr.qr_svg(link, "Join ITP Open"))


@router.post("/poster/renew", name="admin_poster_renew")
def poster_renew(request: Request, db: Db, admin: Admin) -> Response:
    """Replace the poster's link; the printed poster stops working at once."""
    auth.renew_poster(db, admin)
    return _redirect(request, "/admin?renewed=1")


@router.post("/resets", response_class=HTMLResponse, name="admin_reset")
def reset_link(request: Request, db: Db, admin: Admin, form: Form) -> Response:
    """Make a password reset link for a player and show it once."""
    player = _player(db, form.get("player"))
    try:
        if player is None:
            raise service.AdminError("Pick a player")
        link = service.create_reset_link(db, request.app.state.settings, admin, player)
    except service.AdminError as err:
        return _index(request, db, status_code=422, reset_error=str(err))
    return _index(request, db, reset=link, reset_qr=qr.qr_svg(link.url, "Reset password"))


@router.post("/admins", response_class=HTMLResponse, name="admin_admins")
def admins(request: Request, db: Db, admin: Admin, form: Form) -> Response:
    """Make a player an admin (`grant` 1) or revoke their rights (`grant` 0); never your own."""
    player = _player(db, form.get("player_id"))
    grant = str(form.get("grant", ""))
    try:
        if player is None or grant not in ("0", "1"):
            raise service.AdminError("Pick a player")
        service.set_admin(db, request.app.state.settings, admin, player, grant == "1")
    except service.AdminError as err:
        return _index(request, db, status_code=422, admins_error=str(err))
    flag = "granted" if grant == "1" else "revoked"
    return _redirect(request, f"/admin?{flag}={player.id}#admins-h")


@router.post("/matches/{match_id}/status", response_class=HTMLResponse, name="admin_match_status")
def match_status(request: Request, db: Db, admin: Admin, form: Form, match_id: int) -> Response:
    """Set a disputed match back to `active`, or `void` any match (form field `status`)."""
    match = _load(db, match_id)
    try:
        matches_service.admin_set_status(
            db, request.app.state.settings, match, admin, str(form.get("status", ""))
        )
    except matches_service.MatchError as err:
        return _index(request, db, status_code=422, error=str(err))
    return _redirect(request, "/admin")


def _entry_for(request: Request, match: Match) -> Entry:
    """The edit form's values for a match as it is now."""
    entry = Entry(best_of=match.best_of, played_at=_local_minute(request, match.played_at))
    if match.detailed:
        rows = [(str(g.reporter_points), str(g.opponent_points)) for g in match.games]
        entry.games = rows + [("", "")] * (MAX_GAMES - len(rows))
    else:
        entry.quick = True
        entry.quick_me, entry.quick_opp = str(match.reporter_games), str(match.opponent_games)
    return entry


def _edit_page(
    request: Request, match: Match, entry: Entry, status_code: int = 200, error: str | None = None
) -> HTMLResponse:
    return _render(
        request,
        "admin/match_edit.html",
        status_code,
        match=match,
        entry=entry,
        error=error,
        formats=FORMATS,
        game_numbers=range(1, MAX_GAMES + 1),
    )


@router.get("/matches/{match_id}/edit", response_class=HTMLResponse, name="admin_match_edit")
def match_edit(request: Request, db: Db, admin: Admin, match_id: int) -> HTMLResponse:
    """The correction form for one match: format, scores and date."""
    match = _load(db, match_id)
    return _edit_page(request, match, _entry_for(request, match))


@router.post("/matches/{match_id}/edit", response_class=HTMLResponse, name="admin_match_correct")
def match_correct(request: Request, db: Db, admin: Admin, form: Form, match_id: int) -> Response:
    """Correct format, scores and date; on invalid input nothing changes and the form is shown again (422)."""
    match = _load(db, match_id)
    entry = Entry.from_form(form)
    original = _local_minute(request, match.played_at)
    try:
        games, quick = entry.scores()
        matches_service.admin_correct(
            db,
            request.app.state.settings,
            match,
            admin,
            entry.best_of,
            games=games,
            quick=quick,
            played_local=None if entry.played_at in ("", original) else entry.played_local(),
        )
    except matches_service.MatchError as err:
        return _edit_page(request, match, entry, 422, str(err))
    return _redirect(request, f"/matches/{match_id}")


@router.post("/merge", response_class=HTMLResponse, name="admin_merge")
def merge(request: Request, db: Db, admin: Admin, form: Form) -> Response:
    """Merge the player in `remove` into the one in `keep`."""
    keep, remove = _player(db, form.get("keep")), _player(db, form.get("remove"))
    try:
        if keep is None or remove is None:
            raise service.AdminError("Pick both players")
        service.merge_players(db, request.app.state.settings, keep, remove)
    except service.AdminError as err:
        return _index(request, db, status_code=422, merge_error=str(err))
    return _redirect(request, f"/admin?merged={keep.id}#merge-h")
