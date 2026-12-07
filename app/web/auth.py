"""Sign-in routes: request a link, confirm it, onboard, sign out."""

import time
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Player
from app.services import auth, mail
from app.web.deps import CurrentUser

router = APIRouter(prefix="/auth", include_in_schema=False)

PENDING_SECONDS = 60 * 60
Db = Annotated[Session, Depends(get_db)]


def _render(request: Request, template: str, /, status_code: int = 200, **context) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context, status_code=status_code)


def _redirect(request: Request, path: str, status_code: int = 303) -> RedirectResponse:
    """Redirect to an app path (starting with `/`), adding `ROOT_PATH`."""
    return RedirectResponse(request.scope.get("root_path", "") + path, status_code=status_code)


def _with_next(path: str, next_url: str) -> str:
    return path if next_url == "/" else f"{path}?next={quote(next_url, safe='/')}"


def _sign_in(request: Request, player: Player) -> None:
    """Start a fresh session for `player`."""
    request.session.clear()
    request.session["pid"] = player.id


def _pending_email(request: Request) -> str | None:
    """The email waiting for onboarding, if the cookie still holds a recent one."""
    pending = request.session.get("pending")
    if isinstance(pending, dict) and time.time() - pending.get("at", 0) < PENDING_SECONDS:
        return pending.get("email")
    return None


@router.get("/login", response_class=HTMLResponse, name="login")
def login_form(request: Request, user: CurrentUser, next: str = "/"):
    """The email form; someone already signed in goes on to `next`."""
    next_url = auth.safe_next(next)
    if user is not None:
        return _redirect(request, next_url)
    return _render(request, "auth/login.html", next_url=next_url, email="", error=None)


@router.post("/login", response_class=HTMLResponse, name="login_submit")
def login_submit(
    request: Request,
    background: BackgroundTasks,
    db: Db,
    email: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
):
    """Email a sign-in link. The answer is the same whether or not an account exists."""
    state = request.app.state
    settings = state.settings
    next_url = auth.safe_next(next)
    email = auth.normalize_email(email)

    def refuse(message: str, status_code: int):
        return _render(request, "auth/login.html", status_code, next_url=next_url, email=email, error=message)

    if not auth.valid_email(email):
        return refuse("Enter a valid email address.", 422)
    if not auth.email_allowed(email, settings.email_domains):
        domains = ", ".join(settings.email_domains)
        return refuse(f"Only addresses from {domains} can sign in.", 422)
    client_ip = request.client.host if request.client else "unknown"
    if not (state.email_limiter.hit(email) and state.ip_limiter.hit(client_ip)):
        return refuse("Too many sign-in requests. Wait a few minutes and try again.", 429)

    raw = auth.create_token(db, email, auth.LINK_TTL)
    body = state.templates.get_template("emails/login.txt").render(
        url=auth.login_url(settings, raw, next_url), minutes=auth.LINK_MINUTES
    )
    background.add_task(mail.send_safely, state.mailer, email, "Your Spin Physics sign-in link", body)
    request.session["sent_to"] = email
    return _redirect(request, "/auth/sent")


@router.get("/sent", response_class=HTMLResponse, name="sent")
def sent(request: Request):
    """ "Check your inbox"; shows the address the link went to when this browser asked for it."""
    return _render(request, "auth/sent.html", email=request.session.get("sent_to"), minutes=auth.LINK_MINUTES)


@router.get("/confirm", response_class=HTMLResponse, name="confirm")
def confirm_form(request: Request, db: Db, token: str = "", next: str = "/"):
    """A page with a "Sign in" button. Looking at it does not use the token up."""
    valid = bool(token) and auth.peek_token(db, token) is not None
    return _render(
        request,
        "auth/confirm.html",
        200 if valid else 400,
        token=token,
        next_url=auth.safe_next(next),
        valid=valid,
        minutes=auth.LINK_MINUTES,
    )


@router.post("/confirm", response_class=HTMLResponse, name="confirm_submit")
def confirm_submit(
    request: Request,
    db: Db,
    token: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
):
    """Use the token up; sign in a known player or send a new one to onboarding."""
    next_url = auth.safe_next(next)
    email = auth.consume_token(db, token) if token else None
    if email is None:
        return _render(
            request,
            "auth/confirm.html",
            400,
            token="",
            next_url=next_url,
            valid=False,
            minutes=auth.LINK_MINUTES,
        )
    player = auth.find_player(db, email)
    if player is not None:
        auth.record_login(db, player)
        _sign_in(request, player)
        return _redirect(request, next_url)
    request.session.clear()
    request.session["pending"] = {"email": email, "at": int(time.time())}
    return _redirect(request, _with_next("/auth/welcome", next_url))


def _picker_context(color: str, face: str) -> dict:
    return {
        "colors": auth.AVATAR_COLORS,
        "faces": auth.AVATAR_FACES,
        "color": color if color in auth.AVATAR_COLORS else "orange",
        "face": face if face in auth.AVATAR_FACES else "happy",
    }


@router.get("/welcome", response_class=HTMLResponse, name="welcome")
def welcome_form(request: Request, next: str = "/"):
    """Onboarding: name, ball colour and face for a first sign-in."""
    next_url = auth.safe_next(next)
    if _pending_email(request) is None:
        return _redirect(request, _with_next("/auth/login", next_url))
    return _render(
        request, "auth/welcome.html", next_url=next_url, name="", error=None, **_picker_context("", "")
    )


@router.post("/welcome", response_class=HTMLResponse, name="welcome_submit")
def welcome_submit(
    request: Request,
    db: Db,
    name: Annotated[str, Form()] = "",
    color: Annotated[str, Form()] = "",
    face: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
):
    """Create the player and sign them in."""
    next_url = auth.safe_next(next)
    email = _pending_email(request)
    if email is None:
        return _redirect(request, _with_next("/auth/login", next_url))
    try:
        player = auth.onboard(db, email, name, color, face)
    except auth.AuthError as err:
        return _render(
            request,
            "auth/welcome.html",
            422,
            next_url=next_url,
            name=name,
            error=str(err),
            **_picker_context(color, face),
        )
    _sign_in(request, player)
    return _redirect(request, next_url)


@router.get("/faces", response_class=HTMLResponse, name="faces")
def faces(request: Request, color: str = "", face: str = ""):
    """The avatar preview and face grid in a colour; an htmx fragment."""
    return _render(request, "auth/_picker.html", **_picker_context(color, face))


@router.post("/logout", name="logout")
def logout(request: Request) -> Response:
    """End the session."""
    request.session.clear()
    return _redirect(request, "/")
