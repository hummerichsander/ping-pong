"""Request dependencies and middleware: current user, access checks and the Origin check."""

from collections.abc import Callable
from typing import Annotated
from urllib.parse import quote, urlsplit

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import Settings
from app.db import get_db
from app.models import Player
from app.services import board, queries
from app.services.auth import is_admin, safe_next
from app.timeutil import utcnow

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
MAX_ID_DIGITS = 18  # SQLite integers stop at 2**63 - 1 (19 digits)


def form_id(value: object) -> int | None:
    """A row id from a form field or query parameter: ASCII digits that SQLite can store, otherwise None."""
    text = str(value or "").strip()
    return int(text) if text.isascii() and text.isdecimal() and len(text) <= MAX_ID_DIGITS else None


def get_current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> Player | None:
    """The signed-in player, or None. A deleted player's old cookie is ignored.

    The result is also stored on `request.state` (`user`, `current_user`, `is_admin`, `badges`) for templates;
    `badges` is the player's `queries.Badges`, or None when signed out.
    Ended board posts are deleted first, for every request (Decision 45).
    A signed-in player's cookie is set again, which renews it for `SESSION_DAYS` (Finding 6).
    """
    board.purge_expired(db, utcnow())
    player = None
    pid = request.session.get("pid")
    if isinstance(pid, int):
        player = db.get(Player, pid)
        if player is not None and player.deleted_at is not None:
            player = None
        if player is not None:
            request.session["pid"] = pid
    request.state.user = request.state.current_user = player
    request.state.is_admin = is_admin(player)
    request.state.badges = queries.badges(db, player, request.state.is_admin, utcnow()) if player else None
    return player


CurrentUser = Annotated[Player | None, Depends(get_current_user)]


def _path_without_root(request: Request, url: str | None = None) -> str:
    """The path and query of `url` (default: this request) without the `ROOT_PATH` prefix, for `next`."""
    parts = urlsplit(url) if url is not None else urlsplit(str(request.url))
    path = parts.path
    root = request.scope.get("root_path", "")
    if root and path.startswith(root + "/"):
        path = path[len(root) :]
    return path + (f"?{parts.query}" if parts.query else "")


def require_user(request: Request, user: CurrentUser) -> Player:
    """The signed-in player; anyone else goes to the sign-in page and comes back afterwards.

    A normal request gets a 303. An htmx request gets 401 with `HX-Redirect`, so the browser loads the sign-in
    page instead of swapping it into a fragment; `next` is then the page the browser shows (`HX-Current-URL`).
    """
    if user is None:
        root = request.scope.get("root_path", "")
        htmx = request.headers.get("hx-request") == "true"
        current = request.headers.get("hx-current-url") if htmx else None
        target = quote(safe_next(_path_without_root(request, current)), safe="/")
        login = f"{root}/auth/login?next={target}"
        if htmx:
            raise HTTPException(status_code=401, headers={"HX-Redirect": login})
        raise HTTPException(status_code=303, headers={"Location": login})
    return user


def require_admin(request: Request, user: CurrentUser) -> Player:
    """The signed-in admin; anyone else gets 404, so the admin pages don't show up."""
    if not is_admin(user):
        raise HTTPException(status_code=404)
    return user


def _origin(url: str) -> str | None:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower() if parts.scheme and parts.netloc else None


class OriginCheckMiddleware:
    """CSRF protection (Decision 10): unsafe methods need an Origin, or else Referer, from this site."""

    def __init__(
        self,
        app: ASGIApp,
        settings: Settings,
        page: Callable[[Request, int], Response | None] | None = None,
    ) -> None:
        """`page(request, status)` renders the styled refusal; None, or a None answer, means plain text."""
        self.app = app
        self.page = page
        self.allowed = {settings.base_origin}
        if settings.debug:
            self.allowed.add("http://testserver")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            source = headers.get("origin")
            origin = _origin(source) if source else _origin(headers.get("referer", ""))
            if origin not in self.allowed:
                response = self._refusal(scope, receive, headers.get("hx-request") == "true")
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def _refusal(self, scope: Scope, receive: Receive, htmx: bool) -> Response:
        """The styled 403 page for a browser, today's plain text for htmx or when the page can't render.

        The request body is never read: the page is built from the headers and the session alone.
        """
        response = None
        if self.page is not None and not htmx:
            try:
                response = self.page(Request(scope, receive), 403)
            except Exception:
                response = None
        return response or PlainTextResponse("Forbidden: cross-site request", status_code=403)
