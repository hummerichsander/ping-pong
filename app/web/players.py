"""Player profiles and the signed-in player's own settings. See docs/spec.md, Players and Pages."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Player
from app.services import auth, players, qr, queries
from app.timeutil import to_local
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
        "env_admin": auth.is_env_admin(request.app.state.settings, user),
        "delete_error": None,
        "name": user.display_name,
        "error": None,
        "error_field": None,
        "saved": False,
        "password_saved": False,
        "password_error": None,
        "password_error_field": None,
        "contact": user.contact or "",
        "contact_error": None,
        "contact_saved": False,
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
        request,
        "players/profile.html",
        profile=data,
        own=user is not None and user.id == player.id,
        show_contact=user is not None and not player.is_deleted and bool(player.contact),
    )


@router.get("/me", response_class=HTMLResponse, name="settings")
def settings_form(request: Request, user: User, saved: str = "") -> HTMLResponse:
    """Name, colour and face, how to reach me, change password, invite a colleague and deleting the account of
    the signed-in player. `?saved=1`, `password` or `contact` shows the matching confirmation."""
    return _settings_page(
        request,
        user,
        saved=saved == "1",
        password_saved=saved == "password",
        contact_saved=saved == "contact",
    )


@router.post("/me", response_class=HTMLResponse, name="settings_save")
def settings_save(
    request: Request,
    db: Db,
    user: User,
    name: Annotated[str, Form()] = "",
    color: Annotated[str, Form()] = "",
    face: Annotated[str, Form()] = "",
):
    """Save name, colour and face; a refusal shows the form again with the reason on the field it concerns."""
    try:
        players.update_profile(db, request.app.state.settings, user, name, color, face)
    except auth.AuthError as err:
        return _settings_page(
            request,
            user,
            422,
            name=name,
            error=str(err),
            error_field=err.field,
            **_picker_context(color, face),
        )
    return RedirectResponse(request.scope.get("root_path", "") + "/me?saved=1", status_code=303)


@router.post("/me/contact", response_class=HTMLResponse, name="contact_save")
def contact_save(request: Request, db: Db, user: User, contact: Annotated[str, Form()] = ""):
    """Save, change or clear the "how to reach me" line; a refusal answers 422 with the error on its field."""
    try:
        players.update_contact(db, user, contact)
    except auth.AuthError as err:
        return _settings_page(request, user, 422, contact=contact, contact_error=str(err))
    return RedirectResponse(
        request.scope.get("root_path", "") + "/me?saved=contact#contact-h", status_code=303
    )


@router.post("/me/delete", name="account_delete")
def account_delete(request: Request, db: Db, user: User) -> Response:
    """Anonymise the account and sign out; the admin from the environment can't be deleted (422)."""
    try:
        players.delete_account(db, request.app.state.settings, user)
    except auth.AuthError as err:
        return _settings_page(request, user, 422, delete_error=str(err))
    request.session.clear()
    return RedirectResponse(request.scope.get("root_path", "") + "/", status_code=303)


@router.post("/me/password", response_class=HTMLResponse, name="password_change")
def password_change(
    request: Request,
    db: Db,
    user: User,
    current: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password2: Annotated[str, Form()] = "",
):
    """Change the password; it needs the current one. A refusal answers 422 and changes nothing; after
    `FAILS_PER_NAME` wrong current passwords in 15 minutes it answers 429, like sign-in."""
    if auth.is_env_admin(request.app.state.settings, user):
        return _settings_page(
            request,
            user,
            422,
            password_error=(
                "This password is set by the server (ADMIN_PASSWORD). Change it there and restart."
            ),
        )
    limiter, key = request.app.state.password_limiter, str(user.id)
    if limiter.blocked(key):
        return _settings_page(
            request, user, 429, password_error="Too many tries. Wait a few minutes and try again."
        )
    try:
        if password != password2:
            raise auth.AuthError("The two new passwords don't match.", "password2")
        auth.change_password(db, user, current, password)
    except auth.AuthError as err:
        if isinstance(err, auth.WrongPasswordError):
            limiter.hit(key)
        return _settings_page(request, user, 422, password_error=str(err), password_error_field=err.field)
    return RedirectResponse(request.scope.get("root_path", "") + "/me?saved=password", status_code=303)


@router.post("/me/invite", response_class=HTMLResponse, name="invite")
def invite(request: Request, db: Db, user: User) -> HTMLResponse:
    """Make a single-use invite and show its QR code and link (POST: it creates a token)."""
    settings = request.app.state.settings
    raw = auth.create_invite(db, user)
    link = auth.join_url(settings, raw)
    token = auth.join_token(db, raw)
    return _render(
        request,
        "players/invite.html",
        link=link,
        qr=qr.qr_svg(link, "Join ITP Open"),
        until=to_local(token.expires_at, settings).strftime("%H:%M"),
    )
