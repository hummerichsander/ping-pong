"""Sign-in routes: name and password, join links and onboarding, sign out."""

import time
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Player
from app.services import auth
from app.web.deps import CurrentUser

router = APIRouter(prefix="/auth", include_in_schema=False)
# `GET /join` sits outside the `/auth` prefix, because the QR codes hold it.
join_router = APIRouter(include_in_schema=False)

Db = Annotated[Session, Depends(get_db)]


def _render(request: Request, template: str, /, status_code: int = 200, **context) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context, status_code=status_code)


def _redirect(request: Request, path: str, status_code: int = 303) -> RedirectResponse:
    """Redirect to an app path (starting with `/`), adding `ROOT_PATH`."""
    return RedirectResponse(request.scope.get("root_path", "") + path, status_code=status_code)


def _sign_in(request: Request, player: Player) -> None:
    """Start a fresh session for `player`."""
    request.session.clear()
    request.session["pid"] = player.id


def _pending_join(request: Request) -> int | None:
    """The id of the join token this browser scanned, if the cookie still holds a recent one."""
    pending = request.session.get("join")
    if isinstance(pending, dict) and time.time() - pending.get("at", 0) < auth.JOIN_PENDING_S:
        tid = pending.get("tid")
        return tid if isinstance(tid, int) else None
    return None


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/login", response_class=HTMLResponse, name="login")
def login_form(request: Request, user: CurrentUser, next: str = "/"):
    """The sign-in form; someone already signed in goes on to `next`."""
    next_url = auth.safe_next(next)
    if user is not None:
        return _redirect(request, next_url)
    return _render(request, "auth/login.html", next_url=next_url, name="", error=None)


@router.post("/login", response_class=HTMLResponse, name="login_submit")
def login_submit(
    request: Request,
    db: Db,
    name: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
):
    """Sign in by name and password. An unknown name and a wrong password get the same answer."""
    state = request.app.state
    next_url = auth.safe_next(next)
    key, ip = auth.name_key(name), _client_ip(request)

    def refuse(message: str, status_code: int):
        return _render(request, "auth/login.html", status_code, next_url=next_url, name=name, error=message)

    if state.name_limiter.blocked(key) or state.ip_limiter.blocked(ip):
        return refuse("Too many tries. Wait a few minutes and try again.", 429)
    player = auth.authenticate(db, name, password)
    if player is None:
        state.name_limiter.hit(key)
        state.ip_limiter.hit(ip)
        return refuse("That name and password don't match.", 422)
    _sign_in(request, player)
    return _redirect(request, next_url)


@join_router.get("/join", response_class=HTMLResponse, name="join")
def join(request: Request, db: Db, user: CurrentUser, t: str = ""):
    """Where the QR codes lead. A valid token is kept in the session for onboarding and not used up."""
    if user is not None:
        return _redirect(request, "/")
    token = auth.join_token(db, t)
    if token is None:
        return _render(request, "auth/join_invalid.html", 400)
    request.session.clear()
    request.session["join"] = {"tid": token.id, "at": int(time.time())}
    return _redirect(request, "/auth/welcome")


def _picker_context(color: str, face: str) -> dict:
    return {
        "colors": auth.AVATAR_COLORS,
        "faces": auth.AVATAR_FACES,
        "color": color if color in auth.AVATAR_COLORS else "orange",
        "face": face if face in auth.AVATAR_FACES else "happy",
    }


def _welcome_page(
    request: Request,
    status_code: int = 200,
    *,
    name: str = "",
    error=None,
    error_field=None,
    color="",
    face="",
):
    return _render(
        request,
        "auth/welcome.html",
        status_code,
        name=name,
        error=error,
        error_field=error_field,
        **_picker_context(color, face),
    )


@router.get("/welcome", response_class=HTMLResponse, name="welcome")
def welcome_form(request: Request, db: Db):
    """Onboarding: name, ball colour, face and password, after scanning a join link."""
    tid = _pending_join(request)
    if tid is None or auth.join_token_by_id(db, tid) is None:
        return _render(request, "auth/join_invalid.html", 400)
    return _welcome_page(request)


@router.post("/welcome", response_class=HTMLResponse, name="welcome_submit")
def welcome_submit(
    request: Request,
    db: Db,
    name: Annotated[str, Form()] = "",
    color: Annotated[str, Form()] = "",
    face: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password2: Annotated[str, Form()] = "",
):
    """Create the player and sign them in."""
    tid = _pending_join(request)
    if tid is None:
        return _render(request, "auth/join_invalid.html", 400)
    try:
        if password != password2:
            raise auth.AuthError("The two passwords don't match.", "password2")
        player = auth.register(db, tid, name, password, color, face)
    except auth.JoinLinkError:
        return _render(request, "auth/join_invalid.html", 400)
    except auth.AuthError as err:
        return _welcome_page(
            request, 422, name=name, error=str(err), error_field=err.field, color=color, face=face
        )
    _sign_in(request, player)
    return _redirect(request, "/")


def _reset_page(
    request: Request,
    token: str,
    status_code: int = 200,
    error: str | None = None,
    error_field: str | None = None,
):
    return _render(
        request,
        "auth/reset.html",
        status_code,
        token=token,
        error=error,
        error_field=error_field,
        invalid=False,
    )


@router.get("/reset", response_class=HTMLResponse, name="reset")
def reset_form(request: Request, db: Db, t: str = ""):
    """The new-password form for a reset link; the link isn't used up here."""
    if auth.reset_token(db, t) is None:
        return _render(request, "auth/reset.html", 400, token="", error=None, invalid=True)
    return _reset_page(request, t)


@router.post("/reset", response_class=HTMLResponse, name="reset_submit")
def reset_submit(
    request: Request,
    db: Db,
    t: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password2: Annotated[str, Form()] = "",
):
    """Set the new password, use the link up and sign in."""
    if auth.reset_token(db, t) is None:
        return _render(request, "auth/reset.html", 400, token="", error=None, invalid=True)
    try:
        if password != password2:
            raise auth.AuthError("The two passwords don't match.", "password2")
        player = auth.reset_password(db, t, password)
    except auth.AuthError as err:
        return _reset_page(request, t, 422, str(err), err.field)
    _sign_in(request, player)
    return _redirect(request, "/")


@router.get("/faces", response_class=HTMLResponse, name="faces")
def faces(request: Request, color: str = "", face: str = ""):
    """The avatar preview and face grid in a colour; an htmx fragment."""
    return _render(request, "auth/_picker.html", **_picker_context(color, face))


@router.post("/logout", name="logout")
def logout(request: Request) -> Response:
    """End the session."""
    request.session.clear()
    return _redirect(request, "/")
