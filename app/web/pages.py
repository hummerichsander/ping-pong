"""Home, leaderboard, privacy and developer pages."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import board, queries
from app.timeutil import utcnow
from app.web.deps import CurrentUser

router = APIRouter()

Db = Annotated[Session, Depends(get_db)]


@router.get("/", response_class=HTMLResponse, include_in_schema=False, name="home")
def home(request: Request, db: Db, user: CurrentUser) -> HTMLResponse:
    """The landing page: hero, your rank card and the board strip (signed in), semester counters, top
    players, latest matches."""
    settings = request.app.state.settings
    context = {
        "counters": queries.semester_counters(db, settings),
        "podium": queries.podium(db, 6),
        "matches": queries.latest_matches(db, 4),
        "awards": queries.recent_awards(db, 3),
        "card": queries.rank_card(db, settings, user) if user else None,
        "posts": board.open_posts(db, settings, user, utcnow(), limit=3) if user else None,
    }
    return request.app.state.templates.TemplateResponse(request, "home.html", context)


@router.get("/leaderboard", response_class=HTMLResponse, include_in_schema=False, name="leaderboard")
def leaderboard(
    request: Request, db: Db, user: CurrentUser, view: str = "all", refresh: int = 0
) -> HTMLResponse:
    """The leaderboard; `view=semester` ranks by the rating gained this semester.

    An htmx request gets only the table partial. `refresh=1` marks the 30-second poll, whose rows don't
    slide in again.
    """
    view = view if view in queries.VIEWS else "all"
    board = queries.leaderboard(db, request.app.state.settings, view)
    template = (
        "partials/leaderboard_table.html"
        if request.headers.get("hx-request") == "true"
        else "leaderboard.html"
    )
    response = request.app.state.templates.TemplateResponse(
        request, template, {"board": board, "animate": not refresh}
    )
    response.headers["Vary"] = "HX-Request"
    return response


@router.get("/privacy", response_class=HTMLResponse, include_in_schema=False, name="privacy")
def privacy(request: Request, user: CurrentUser) -> HTMLResponse:
    """What is stored and why, with the responsible person from `PRIVACY_CONTACT`."""
    return request.app.state.templates.TemplateResponse(request, "privacy.html")


@router.get("/_styleguide", response_class=HTMLResponse, include_in_schema=False, name="styleguide")
def styleguide(request: Request, user: CurrentUser) -> HTMLResponse:
    """The design-system page: tokens and components on `base.html`. Only available with `DEBUG`."""
    if not request.app.state.settings.debug:
        raise HTTPException(status_code=404)
    return request.app.state.templates.TemplateResponse(request, "dev/styleguide.html")
