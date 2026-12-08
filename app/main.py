"""FastAPI application factory."""

import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from app.config import Settings, get_settings
from app.db import make_engine
from app.services import admin as admin_service
from app.services.auth import FAIL_WINDOW_S, FAILS_PER_IP, FAILS_PER_NAME, RateLimiter
from app.web import admin, auth, board, matches, pages, players, stats
from app.web.deps import OriginCheckMiddleware, get_current_user
from app.web.templating import setup_templates

APP_DIR = Path(__file__).parent

ERROR_PAGES = {403: "errors/403.html", 404: "errors/404.html", 500: "errors/500.html"}


def _error_page(request: Request, status: int, **context: object) -> Response | None:
    """The styled page for `status`, or None when it can't be rendered (the caller then falls back).

    For 403 and 404 the signed-in player is looked up again, since the dependency that normally does it may
    not have run; a 500 is shown signed out, because the session or database may be what broke.
    """
    try:
        if status != 500 and "session" in request.scope:
            with request.app.state.sessionmaker() as db:
                get_current_user(request, db)
        return request.app.state.templates.TemplateResponse(
            request, ERROR_PAGES[status], {"status": status, **context}, status_code=status
        )
    except Exception:
        return None


def _app_path(request: Request) -> str:
    """The request path without `ROOT_PATH`, which uvicorn passes in as `scope["root_path"]`.

    Inside a mount (`/static`) Starlette extends `root_path` and keeps the original in `app_root_path`.
    """
    scope = request.scope
    return request.url.path.removeprefix(scope.get("app_root_path", scope.get("root_path", "")))


async def _http_error(request: Request, exc: StarletteHTTPException) -> Response:
    """Render 403 and 404 as pages for browsers; redirects, 401, 422, htmx and static files stay as before."""
    path = _app_path(request)
    wants_page = request.headers.get("hx-request") != "true" and not path.startswith("/static/")
    if exc.status_code in (403, 404) and wants_page:
        page = _error_page(request, exc.status_code)
        if page is not None:
            page.headers.update(exc.headers or {})
            return page
    return await http_exception_handler(request, exc)


async def _server_error(request: Request, exc: Exception) -> Response:
    """A 500 page without the traceback (unless `DEBUG`); `/healthz` keeps answering JSON."""
    if _app_path(request) == "/healthz":
        return JSONResponse({"status": "error"}, status_code=500)
    detail = None
    if request.app.state.settings.debug:
        detail = "".join(traceback.format_exception(exc))
    page = _error_page(request, 500, detail=detail)
    return page if page is not None else HTMLResponse("Something went wrong.", status_code=500)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """On start, make sure the admin of `ADMIN_NAME` and `ADMIN_PASSWORD` exists (Decision 43).

    Without a `players` table (not migrated or seeded yet) it logs a warning and skips it.
    """
    settings: Settings = app.state.settings
    if settings.admin_name:
        if inspect(app.state.engine).has_table("players"):
            with app.state.sessionmaker() as db:
                admin_service.ensure_env_admin(db, settings)
        else:
            logging.getLogger(__name__).warning(
                "ADMIN_NAME is set but the database has no tables yet; "
                "migrate or seed it and restart the app to create the admin"
            )
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app; served with `uvicorn app.main:create_app --factory`."""
    settings = settings or get_settings()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=_lifespan)

    engine = make_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker(engine, expire_on_commit=False)
    app.state.templates = setup_templates(Jinja2Templates(directory=APP_DIR / "templates"), settings)

    app.state.name_limiter = RateLimiter(FAILS_PER_NAME, FAIL_WINDOW_S)
    app.state.ip_limiter = RateLimiter(FAILS_PER_IP, FAIL_WINDOW_S)
    app.state.password_limiter = RateLimiter(FAILS_PER_NAME, FAIL_WINDOW_S)  # /me/password, by player id

    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _server_error)

    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    # The last middleware added is the outermost: the Origin check runs inside the session, so its 403 page
    # can show the signed-in header (Decision 40).
    app.add_middleware(OriginCheckMiddleware, settings=settings, page=_error_page)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="itp_open_session",
        max_age=settings.session_days * 86400,
        same_site="lax",
        https_only=settings.secure_cookies,
    )

    app.include_router(pages.router)
    app.include_router(auth.router)
    app.include_router(auth.join_router)
    app.include_router(matches.router)
    app.include_router(players.router)
    app.include_router(stats.router)
    app.include_router(board.router)
    app.include_router(admin.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app
