"""The "Up for a game?" board: `/play` and its forms. See docs/spec.md, Up for a game?"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_db
from app.models import GamePost, Player
from app.services import board, queries
from app.services.auth import is_admin
from app.timeutil import to_local, utcnow
from app.web.deps import require_user

router = APIRouter(include_in_schema=False)

Db = Annotated[Session, Depends(get_db)]
User = Annotated[Player, Depends(require_user)]
HOME = "home"  # the one `back` value besides the default; never a URL


def _form_values(own: board.PostView | None, settings: Settings) -> dict[str, str]:
    """The form's starting values: the player's own post in local `HH:MM`, or "Now" with nothing else."""
    if own is None:
        return {"when": "now", "start": "", "until": "", "note": ""}
    post = own.post
    ends = to_local(post.ends_at, settings)
    return {
        "when": "now" if post.starts_at is None else "later",
        "start": to_local(post.starts_at, settings).strftime("%H:%M") if post.starts_at else "",
        # The next local midnight is the day's end, which the form leaves empty.
        "until": "" if (ends.hour, ends.minute) == (0, 0) else ends.strftime("%H:%M"),
        "note": post.note or "",
    }


def _page(
    request: Request,
    db: Session,
    user: Player,
    status_code: int = 200,
    *,
    values: dict[str, str] | None = None,
    error: str | None = None,
    error_field: str | None = None,
    gone: bool = False,
) -> HTMLResponse:
    settings = request.app.state.settings
    posts = board.open_posts(db, settings, user, utcnow())
    own = posts[0] if posts and posts[0].mine else None
    context = {
        "posts": posts,
        "own": own,
        "values": values if values is not None else _form_values(own, settings),
        "error": error,
        "error_field": error_field,
        "gone": gone,
    }
    return request.app.state.templates.TemplateResponse(
        request, "board/play.html", context, status_code=status_code
    )


def _redirect(request: Request, db: Session, back: str, post_id: int | None = None) -> RedirectResponse:
    """303 to `/play`, or Home for `back=home`, at the post's anchor while the post still exists."""
    target = "/" if back == HOME else "/play"
    if post_id is not None and db.get(GamePost, post_id) is not None:
        target += f"#post-{post_id}"
    return RedirectResponse(request.scope.get("root_path", "") + target, status_code=303)


def _gone(request: Request) -> RedirectResponse:
    return RedirectResponse(request.scope.get("root_path", "") + "/play?gone=1", status_code=303)


@router.get("/play", response_class=HTMLResponse, name="play")
def play(request: Request, db: Db, user: User, gone: int = 0) -> HTMLResponse:
    """The board: your post's form and every open post. Opening it marks the answers on your post seen."""
    if board.mark_seen(db, user):
        request.state.badges = queries.badges(db, user, is_admin(user), utcnow())
    return _page(request, db, user, gone=bool(gone))


@router.post("/play", response_class=HTMLResponse, name="play_save")
def play_save(
    request: Request,
    db: Db,
    user: User,
    when: Annotated[str, Form()] = "now",
    start: Annotated[str, Form()] = "",
    until: Annotated[str, Form()] = "",
    note: Annotated[str, Form()] = "",
    back: Annotated[str, Form()] = "",
) -> Response:
    """Post or change your game; a refusal answers 422 with the form's values and the reason on its field."""
    try:
        post = board.save_post(db, request.app.state.settings, user, when, start, until, note)
    except board.BoardError as err:
        values = {"when": when, "start": start, "until": until, "note": note}
        return _page(request, db, user, 422, values=values, error=str(err), error_field=err.field)
    return _redirect(request, db, back, post.id)


@router.post("/play/delete", name="play_delete")
def play_delete(request: Request, db: Db, user: User, back: Annotated[str, Form()] = "") -> Response:
    """Take your post down, with the "I'm in" answers on it."""
    board.delete_post(db, user)
    return _redirect(request, db, back)


@router.post("/play/{post_id}/in", response_class=HTMLResponse, name="play_join")
def play_join(
    request: Request, db: Db, user: User, post_id: int, back: Annotated[str, Form()] = ""
) -> Response:
    """Say "I'm in". A post that ended or was taken down shows "That game is off."; your own answers 422."""
    try:
        board.join(db, user, post_id)
    except board.BoardError as err:
        if err.field == "gone":
            return _gone(request)
        return _page(request, db, user, 422, error=str(err))
    return _redirect(request, db, back, post_id)


@router.post("/play/{post_id}/out", name="play_leave")
def play_leave(
    request: Request, db: Db, user: User, post_id: int, back: Annotated[str, Form()] = ""
) -> Response:
    """Take "I'm in" back."""
    board.leave(db, user, post_id)
    return _redirect(request, db, back, post_id)
