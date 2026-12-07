"""FastAPI application factory."""

from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker
from starlette.middleware.sessions import SessionMiddleware
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from app.config import Settings, get_settings
from app.db import make_engine
from app.web import pages
from app.web.templating import setup_templates

APP_DIR = Path(__file__).parent


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app; served with `uvicorn app.main:create_app --factory`."""
    settings = settings or get_settings()
    app = FastAPI(root_path=settings.root_path, docs_url=None, redoc_url=None, openapi_url=None)

    engine = make_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker(engine, expire_on_commit=False)
    app.state.templates = setup_templates(Jinja2Templates(directory=APP_DIR / "templates"), settings)

    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="spin_session",
        max_age=settings.session_days * 86400,
        same_site="lax",
        https_only=settings.secure_cookies,
    )

    app.include_router(pages.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app
