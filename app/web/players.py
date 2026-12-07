"""Player profiles and the signed-in player's own settings. See docs/spec.md, Players and Pages."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Player
from app.services import auth, players, queries
from app.web.deps import CurrentUser, require_user

router = APIRouter(include_in_schema=False)

Db = Annotated[Session, Depends(get_db)]
User = Annotated[Player, Depends(require_user)]


def _render(request: Request, template: str, /, status_code: int = 200, **context) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context, status_code=status_code)


def _picker_context(color: str, face: str) -> dict:
    return {
        "colors": auth.AVATAR_COLORS,
        "faces": auth.AVATAR_FACES,
        "color": color if color in auth.AVATAR_COLORS else "orange",
        "face": face if face in auth.AVATAR_FACES else "happy",
    }


def _settings_page(request: Request, user: Player, status_code: int = 200, **overrides) -> HTMLResponse:
    context = {
        "name": user.display_name,
        "error": None,
        "saved": False,
        **_picker_context(user.avatar_color, user.avatar_face),
        **overrides,
    }
    return _render(request, "players/settings.html", status_code, **context)


@router.get("/players/{player_id}", response_class=HTMLResponse, name="profile")
def profile(request: Request, db: Db, user: CurrentUser, player_id: int) -> HTMLResponse:
    """A player's public profile; a deleted player's shows as "Former player" with the matches."""
    player = db.get(Player, player_id)
    if player is None:
        raise HTTPException(status_code=404)
    data = queries.profile(db, request.app.state.settings, player)
    return _render(
        request, "players/profile.html", profile=data, own=user is not None and user.id == player.id
    )


@router.get("/me", response_class=HTMLResponse, name="settings")
def settings_form(request: Request, user: User, saved: int = 0) -> HTMLResponse:
    """Name, ball colour and face of the signed-in player, and deleting the account."""
    return _settings_page(request, user, saved=bool(saved))


@router.post("/me", response_class=HTMLResponse, name="settings_save")
def settings_save(
    request: Request,
    db: Db,
    user: User,
    name: Annotated[str, Form()] = "",
    color: Annotated[str, Form()] = "",
    face: Annotated[str, Form()] = "",
):
    """Save name, colour and face; a refused name shows the form again with the reason."""
    try:
        players.update_profile(db, user, name, color, face)
    except auth.AuthError as err:
        return _settings_page(request, user, 422, name=name, error=str(err), **_picker_context(color, face))
    return RedirectResponse(request.scope.get("root_path", "") + "/me?saved=1", status_code=303)


@router.post("/me/delete", name="account_delete")
def account_delete(request: Request, db: Db, user: User) -> Response:
    """Anonymise the account and sign out."""
    players.delete_account(db, request.app.state.settings, user)
    request.session.clear()
    return RedirectResponse(request.scope.get("root_path", "") + "/", status_code=303)
