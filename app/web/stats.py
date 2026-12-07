"""Stats, awards, the semester archive and the About page. All public and read-only."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.domain import elo, semesters
from app.services import queries
from app.web.deps import CurrentUser

router = APIRouter(include_in_schema=False)

Db = Annotated[Session, Depends(get_db)]

# One avatar per tier on the About page, lowest tier first.
TIER_AVATARS = (
    ("sky", "sleepy"),
    ("mint", "happy"),
    ("orange", "focused"),
    ("lemon", "wink"),
    ("lilac", "cool"),
    ("rose", "smug"),
    ("cream", "grin"),
)


def _render(request: Request, template: str, **context) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context)


@router.get("/stats", response_class=HTMLResponse, name="stats")
def stats(request: Request, db: Db, user: CurrentUser) -> HTMLResponse:
    """Matches per week, the weekday-and-hour heatmap, biggest upsets, longest games and top rivalries."""
    settings = request.app.state.settings
    weekly = queries.weekly_counts(db, settings, weeks=16)
    grid = queries.heatmap(db, settings)
    peak = max(max(row) for row in grid)
    busiest = None
    if peak:
        day, hour = next((d, h) for d, row in enumerate(grid) for h, n in enumerate(row) if n == peak)
        busiest = (day, hour, peak)
    return _render(
        request,
        "stats.html",
        weekly=weekly,
        grid=grid,
        busiest=busiest,
        upsets=queries.biggest_upsets(db),
        long_games=queries.longest_games(db),
        rivalries=queries.rivalries(db),
    )


@router.get("/awards", response_class=HTMLResponse, name="awards")
def awards(request: Request, db: Db, user: CurrentUser) -> HTMLResponse:
    """Every award with its holders, rarest first; awards nobody has earned are greyed."""
    return _render(request, "awards.html", entries=queries.award_holders(db))


@router.get("/semesters", response_class=HTMLResponse, name="archive")
def archive_index(request: Request, db: Db, user: CurrentUser) -> HTMLResponse:
    """The past semesters, newest first."""
    settings = request.app.state.settings
    return _render(
        request,
        "semesters/index.html",
        past=queries.past_semesters(db, settings),
        current=queries.current_semester(settings),
        one_day=timedelta(days=1),
    )


@router.get("/semesters/{key}", response_class=HTMLResponse, name="semester")
def archive_detail(request: Request, db: Db, user: CurrentUser, key: str) -> HTMLResponse:
    """The final table and gain leaderboard of one past semester; anything else is a 404."""
    settings = request.app.state.settings
    try:
        wanted = semesters.from_key(key, settings.summer_start, settings.winter_start)
    except ValueError:
        raise HTTPException(status_code=404) from None
    past = queries.past_semesters(db, settings)
    if wanted.key not in {s.semester.key for s in past}:
        raise HTTPException(status_code=404)
    return _render(
        request,
        "semesters/detail.html",
        data=queries.archive(db, settings, wanted),
        past=past,
        one_day=timedelta(days=1),
    )


@router.get("/about", response_class=HTMLResponse, name="about")
def about(request: Request, user: CurrentUser) -> HTMLResponse:
    """How the Elo maths works, the tiers and every award. The numbers come from `app.domain.elo`."""
    return _render(
        request,
        "about.html",
        start=elo.START,
        provisional=elo.PROVISIONAL_MATCHES,
        k_new=elo.k_factor(0),
        k_settled=elo.k_factor(10_000),
        k_switch=next(n for n in range(1, 1000) if elo.k_factor(n) != elo.k_factor(0)),
        margin_step=elo.margin(2, 0) - elo.margin(1, 0),
        tier_avatars=TIER_AVATARS,
    )
