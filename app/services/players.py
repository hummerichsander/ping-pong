"""Changes to a player's own account: profile settings and deleting the account. See docs/spec.md, Players."""

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import write
from app.models import LoginToken, Player
from app.services.auth import AVATAR_COLORS, AVATAR_FACES, AuthError, clean_name
from app.timeutil import utcnow

FORMER_NAME = "Former player"


def update_profile(db: Session, player: Player, name: str, color: str, face: str) -> Player:
    """Change display name, ball colour and face of `player`.

    Names are 2 to 24 characters and unique ignoring case (the player's own name in another case is fine).
    Raises `AuthError` with a message for the person if something is refused; nothing changes then.
    """
    display_name = clean_name(name)
    if color not in AVATAR_COLORS or face not in AVATAR_FACES:
        raise AuthError("Pick a ball colour and a face.")
    name_key = display_name.lower()
    taken = AuthError("That name is taken. Pick another one.")
    if name_key == FORMER_NAME.lower():
        raise taken
    try:
        with write(db):
            if db.scalar(select(Player.id).where(Player.name_key == name_key, Player.id != player.id)):
                raise taken
            row = db.get(Player, player.id)
            row.display_name = display_name
            row.name_key = name_key
            row.avatar_color = color
            row.avatar_face = face
    except IntegrityError as err:
        raise taken from err
    return row


def delete_account(db: Session, settings: Settings, player: Player) -> None:
    """Anonymise `player`: `deleted_at` is set, the email is removed (also from unused sign-in links), the
    name becomes "Former player" and `name_key` the placeholder `former-{id}`, which keeps the unique key
    free for the next deleted account. Matches stay as they are, so no rating changes and no rebuild is
    needed.

    The caller clears the session. `settings` is unused today and kept for symmetry with the other services.
    """
    del settings
    with write(db):
        row = db.get(Player, player.id)
        if row.deleted_at is not None:
            return
        anonymise(db, row)


def anonymise(db: Session, row: Player) -> None:
    """Turn `row` into a deleted "Former player", as `delete_account` describes. The caller holds `write(db)`;
    `merge_players` uses it too."""
    if row.email:
        db.execute(delete(LoginToken).where(LoginToken.email == row.email))
    row.deleted_at = utcnow()
    row.email = None
    row.last_login_at = None
    row.display_name = FORMER_NAME
    row.name_key = f"former-{row.id}"
