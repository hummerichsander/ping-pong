"""Jinja setup: filters, globals, `url_for` that respects `ROOT_PATH`, and the per-request context."""

from datetime import datetime
from typing import Any

from jinja2 import pass_context
from starlette.requests import Request
from starlette.routing import NoMatchFound
from starlette.templating import Jinja2Templates

from app.config import Settings
from app.domain import semesters
from app.domain.awards import AWARDS
from app.domain.tiers import TIERS
from app.timeutil import to_local, utcnow

MINUS = "−"


def rating(value: float | None) -> str:
    """A rating rounded to a whole number for display; `–` when there is none."""
    return "–" if value is None else str(round(value))


def signed(value: float | None) -> str:
    """A rating change as `+18` or `−18` (real minus sign), rounded; zero stays `0`."""
    if value is None:
        return "–"
    n = round(value)
    if n > 0:
        return f"+{n}"
    if n < 0:
        return f"{MINUS}{-n}"
    return "0"


def ago(dt: datetime | None, now: datetime | None = None) -> str:
    """How long ago a naive UTC datetime was: `just now`, `5 min ago`, `3 h ago`, `2 d ago`, `4 w ago`."""
    if dt is None:
        return "–"
    seconds = int(((now or utcnow()) - dt).total_seconds())
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    if seconds < 14 * 86400:
        return f"{seconds // 86400} d ago"
    return f"{seconds // (7 * 86400)} w ago"


def setup_templates(templates: Jinja2Templates, settings: Settings) -> Jinja2Templates:
    """Register filters, globals and the context hook on `templates`, and return it."""
    env = templates.env

    def local_dt(dt: datetime | None, fmt: str = "%d %b %Y, %H:%M") -> str:
        """A naive UTC datetime shown in the local time zone."""
        return "–" if dt is None else to_local(dt, settings).strftime(fmt)

    def semester_label(key: str) -> str:
        """`2026W` as `WiSe 26/27`; an unknown key is returned unchanged."""
        try:
            return semesters.from_key(key, settings.summer_start, settings.winter_start).label
        except ValueError:
            return key

    @pass_context
    def url_for(context: dict[str, Any], name: str, /, **path_params: Any) -> str:
        """The path of a route, starting with `ROOT_PATH`; never an absolute URL."""
        request: Request = context["request"]
        path = request.app.url_path_for(name, **path_params)
        return request.scope.get("root_path", "") + str(path)

    @pass_context
    def nav_url(context: dict[str, Any], name: str, /, **path_params: Any) -> str:
        """Like `url_for`, but `#` while a page's route doesn't exist yet (home falls back to the root)."""
        try:
            return url_for(context, name, **path_params)
        except NoMatchFound:
            return context["request"].scope.get("root_path", "") + "/" if name == "home" else "#"

    env.filters.update(
        rating=rating, signed=signed, local_dt=local_dt, ago=ago, semester_label=semester_label
    )
    env.globals.update(settings=settings, tiers=TIERS, awards=AWARDS, url_for=url_for, nav_url=nav_url)
    templates.context_processors.append(_user_context)
    return templates


def _user_context(request: Request) -> dict[str, Any]:
    """`current_user` and `is_admin`, as set on `request.state` by the auth dependency."""
    return {
        "current_user": getattr(request.state, "current_user", None),
        "is_admin": getattr(request.state, "is_admin", False),
    }
