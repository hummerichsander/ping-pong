"""Changes to a player's own account: profile settings and deleting the account. See docs/spec.md, Players."""

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import write
from app.domain import board
from app.models import GamePost, GameResponse, Player, Token
from app.services.auth import (
    AVATAR_COLORS,
    AVATAR_FACES,
    FORMER_NAME,
    AuthError,
    clean_name,
    is_env_admin,
    name_key,
)
from app.timeutil import utcnow


def update_profile(
    db: Session, settings: Settings, player: Player, name: str, color: str, face: str
) -> Player:
    """Change display name, ball colour and face of `player`.

    Names are 2 to 24 characters and unique ignoring case (the player's own name in another case is fine).
    The admin from the environment may change case and spacing of the name, but not its `name_key`.
    Raises `AuthError` with a message for the person if something is refused; nothing changes then.
    """
    display_name = clean_name(name)
    if color not in AVATAR_COLORS or face not in AVATAR_FACES:
        raise AuthError("Pick a ball colour and a face.")
    key = name_key(display_name)
    if is_env_admin(settings, player) and key != player.name_key:
        raise AuthError("This name is set by the server (ADMIN_NAME). Change it there.", "name")
    taken = AuthError("That name is taken. Pick another one.", "name")
    if key == FORMER_NAME.lower():
        raise taken
    try:
        with write(db):
            if db.scalar(select(Player.id).where(Player.name_key == key, Player.id != player.id)):
                raise taken
            row = db.get(Player, player.id)
            row.display_name = display_name
            row.name_key = key
            row.avatar_color = color
            row.avatar_face = face
    except IntegrityError as err:
        raise taken from err
    return row


def update_contact(db: Session, player: Player, text: str | None) -> Player:
    """Set or clear `player`'s "how to reach me" line (see docs/spec.md, How to reach me).

    The text is trimmed and runs of whitespace become one space; empty clears it (None). At most
    `board.CONTACT_MAX` characters are left. Plain text: it is never turned into a link. The admin from the
    environment may set it too. Raises `AuthError` with field `contact` when refused; nothing changes then.
    """
    try:
        line = board.clean_line(text, board.CONTACT_MAX, "contact")
    except board.BoardError as err:
        raise AuthError(str(err), "contact") from err
    with write(db):
        row = db.get(Player, player.id)
        row.contact = line
    return row


def delete_account(db: Session, settings: Settings, player: Player) -> None:
    """Anonymise `player`: `deleted_at` is set, the password hash, the admin flag, the "how to reach me" line,
    the player's reset links, their board post and responses, and the unused invites they made are removed,
    the name becomes "Former player" and `name_key` the placeholder `former-{id}`, which keeps the unique key
    free for the next deleted account. Matches stay as they are, so no rating changes and no rebuild is
    needed.

    The caller clears the session. Raises `AuthError` for the admin from the environment, which the server
    owns; nothing changes then.
    """
    if is_env_admin(settings, player):
        raise AuthError("This account is set by the server (ADMIN_NAME) and can't be deleted.")
    with write(db):
        row = db.get(Player, player.id)
        if row.deleted_at is not None:
            return
        anonymise(db, row)


def anonymise(db: Session, row: Player) -> None:
    """Turn `row` into a deleted "Former player", as `delete_account` describes, which includes the "how to
    reach me" line and every board post and response of the player. The caller holds `write(db)`;
    `merge_players` uses it too."""
    db.execute(delete(Token).where(Token.kind == "reset", Token.player_id == row.id))
    db.execute(
        delete(Token).where(Token.kind == "invite", Token.created_by_id == row.id, Token.used_at.is_(None))
    )
    posts = select(GamePost.id).where(GamePost.player_id == row.id)
    db.execute(delete(GameResponse).where(GameResponse.post_id.in_(posts)))
    db.execute(delete(GameResponse).where(GameResponse.player_id == row.id))
    db.execute(delete(GamePost).where(GamePost.player_id == row.id))
    row.contact = None
    row.deleted_at = utcnow()
    row.password_hash = None
    row.is_admin = False
    row.last_login_at = None
    row.display_name = FORMER_NAME
    row.name_key = f"former-{row.id}"
