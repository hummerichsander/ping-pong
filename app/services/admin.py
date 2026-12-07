"""Admin actions that aren't match decisions: sign-in links and merging players. See docs/spec.md, Players.

Match status changes and corrections are `app.services.matches.admin_set_status` and `admin_correct`.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import write
from app.models import LoginToken, Match, Player, PlayerAward, RatingChange
from app.services import auth, ledger
from app.services.players import FORMER_NAME
from app.timeutil import utcnow

LINK_DAYS = 7


class AdminError(ValueError):
    """A refused admin action; the message is meant for the admin."""


@dataclass(frozen=True)
class LoginLink:
    """A freshly made sign-in link. `warning` is set when the email's domain isn't allowed to register."""

    email: str
    url: str
    expires_at: datetime
    warning: str | None


def live_players(db: Session) -> list[Player]:
    """The players that haven't been deleted, by name (for the merge selects)."""
    return list(db.scalars(select(Player).where(Player.deleted_at.is_(None)).order_by(Player.name_key)))


def create_login_link(db: Session, settings: Settings, admin: Player, email: str) -> LoginLink:
    """Make a 7-day sign-in link for `email`, recorded as created by `admin`.

    The domain check is skipped, so the link works for any address; if the domain isn't allowed the result
    carries a warning to show next to it. Raises `AdminError` when `email` isn't an address.
    """
    address = auth.normalize_email(email)
    if not auth.valid_email(address):
        raise AdminError("That doesn't look like an email address")
    ttl = timedelta(days=LINK_DAYS)
    raw = auth.create_token(db, address, ttl, created_by=admin)
    warning = None
    if not auth.email_allowed(address, settings.email_domains):
        warning = "This domain is not in ALLOWED_EMAIL_DOMAINS. The link works, but nobody could request one."
    return LoginLink(address, auth.login_url(settings, raw), utcnow() + ttl, warning)


def merge_players(db: Session, settings: Settings, keep: Player, remove: Player) -> None:
    """Move everything of `remove` to `keep`, anonymise `remove` and rebuild the ledger.

    Every foreign key to `remove` is reassigned first (matches as reporter, opponent and status changer,
    sign-in links created by `remove`); the derived rating changes and awards of `remove` are dropped, since
    the rebuild writes them again. The account is then anonymised like a deleted one (email removed, name
    "Former player"). Refused with `AdminError` when it is the same player, when either is deleted, or when
    the two have played each other, because those matches would become matches against oneself.
    """
    if keep.id == remove.id:
        raise AdminError("Pick two different players")
    with write(db):
        keep_row, remove_row = db.get(Player, keep.id), db.get(Player, remove.id)
        if keep_row is None or remove_row is None or keep_row.is_deleted or remove_row.is_deleted:
            raise AdminError("Both players must have an account that isn't deleted")
        played = db.scalar(
            select(Match.id)
            .where(
                or_(
                    (Match.reporter_id == keep_row.id) & (Match.opponent_id == remove_row.id),
                    (Match.reporter_id == remove_row.id) & (Match.opponent_id == keep_row.id),
                )
            )
            .limit(1)
        )
        if played is not None:
            raise AdminError("These two have played each other; merging would make matches against oneself")
        for column in (Match.reporter_id, Match.opponent_id, Match.status_changed_by_id):
            db.execute(update(Match).where(column == remove_row.id).values({column.key: keep_row.id}))
        db.execute(
            update(LoginToken)
            .where(LoginToken.created_by_id == remove_row.id)
            .values(created_by_id=keep_row.id)
        )
        db.execute(delete(RatingChange).where(RatingChange.player_id == remove_row.id))
        db.execute(delete(PlayerAward).where(PlayerAward.player_id == remove_row.id))
        if remove_row.email:
            db.execute(delete(LoginToken).where(LoginToken.email == remove_row.email))
        remove_row.deleted_at = utcnow()
        remove_row.email = None
        remove_row.last_login_at = None
        remove_row.display_name = FORMER_NAME
        remove_row.name_key = f"former-{remove_row.id}"
        db.flush()
        ledger.rebuild(db, settings)
