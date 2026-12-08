"""Admin actions that aren't match decisions: admins, reset links, merging players. See docs/spec.md, Players.

Match status changes and corrections are `app.services.matches.admin_set_status` and `admin_correct`.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import write
from app.models import Match, Player, PlayerAward, RatingChange, Token
from app.services import auth, ledger, passwords, players


class AdminError(ValueError):
    """A refused admin action; the message is meant for the admin."""


@dataclass(frozen=True)
class ResetLink:
    """A password reset link made for `player`; `url` is shown to the admin once."""

    player: Player
    url: str
    expires_at: datetime


def ensure_env_admin(db: Session, settings: Settings) -> Player | None:
    """Make sure the admin of `ADMIN_NAME` and `ADMIN_PASSWORD` exists; None when they are unset.

    A live player with that `name_key` becomes an admin, otherwise one is created (orange, happy face). The
    password becomes `ADMIN_PASSWORD`, hashed again only when the stored hash doesn't match it or is
    outdated, so a restart with the same password writes nothing but the lookup; the account's unused reset
    links are deleted. Runs in one write.
    """
    if not settings.admin_name:
        return None
    password = settings.admin_password
    with write(db):
        row = auth.find_by_name(db, settings.admin_name)
        if row is None:
            row = Player(
                display_name=settings.admin_name,
                name_key=auth.name_key(settings.admin_name),
                avatar_color="orange",
                avatar_face="happy",
                is_admin=True,
                password_hash=passwords.hash_password(password),
            )
            db.add(row)
            db.flush()
        else:
            row.is_admin = True
            if not passwords.verify(row.password_hash, password) or passwords.needs_rehash(row.password_hash):
                row.password_hash = passwords.hash_password(password)
        db.execute(delete(Token).where(Token.kind == "reset", Token.player_id == row.id))
    return row


def create_reset_link(db: Session, settings: Settings, admin: Player, player: Player) -> ResetLink:
    """A reset link for `player` made by `admin` (valid 7 days, works once; replaces their older one).

    Raises `AdminError` for a deleted player and for the admin from the environment, whose password is
    `ADMIN_PASSWORD`.
    """
    if player.is_deleted:
        raise AdminError("That player has deleted their account")
    if auth.is_env_admin(settings, player):
        raise AdminError(f"{player.display_name}'s password is set by the server (ADMIN_PASSWORD)")
    raw = auth.create_reset(db, player, created_by=admin)
    token = auth.reset_token(db, raw)
    return ResetLink(player=player, url=auth.reset_url(settings, raw), expires_at=token.expires_at)


def live_players(db: Session) -> list[Player]:
    """The players that haven't been deleted, by name (for the merge selects)."""
    return list(db.scalars(select(Player).where(Player.deleted_at.is_(None)).order_by(Player.name_key)))


def set_admin(db: Session, settings: Settings, actor: Player, player: Player, grant: bool) -> None:
    """Make `player` an admin (`grant`) or take their admin rights away, as `actor`, who must be an admin.

    Refused with `AdminError` when `actor` would revoke their own rights (so there is always one admin left),
    when the rights of the admin from the environment would be revoked, and for a deleted player.
    """
    if not grant and actor.id == player.id:
        raise AdminError("You can't take away your own admin rights")
    if not grant and auth.is_env_admin(settings, player):
        raise AdminError(f"{player.display_name}'s admin rights are set by the server (ADMIN_NAME)")
    with write(db):
        actor_row, row = db.get(Player, actor.id), db.get(Player, player.id)
        if actor_row is None or not auth.is_admin(actor_row):
            raise AdminError("Only admins can do this")
        if row is None or row.is_deleted:
            raise AdminError("That player has deleted their account")
        row.is_admin = grant


def merge_players(db: Session, settings: Settings, keep: Player, remove: Player) -> None:
    """Move everything of `remove` to `keep`, anonymise `remove` and rebuild the ledger.

    Every foreign key to `remove` is reassigned first (matches as reporter, opponent and status changer,
    tokens created by `remove`, players it invited); the derived rating changes and awards of `remove` are
    dropped, since the rebuild writes them again. `keep` becomes an admin if `remove` was one. `remove` is
    then anonymised like a deleted one (password and admin flag removed, its reset links dropped, name "Former
    player"). `keep` never ends up as its own inviter.

    Refused with `AdminError` when it is the same player, when either is deleted, when `remove` is the admin
    from the environment (`keep` may be), or when the two have played each other, because those matches would
    become matches against oneself.
    """
    if keep.id == remove.id:
        raise AdminError("Pick two different players")
    if auth.is_env_admin(settings, remove):
        raise AdminError(f"{remove.display_name} is set by the server (ADMIN_NAME) and can't be merged away")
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
            update(Token).where(Token.created_by_id == remove_row.id).values(created_by_id=keep_row.id)
        )
        db.execute(
            update(Player)
            .where(Player.invited_by_id == remove_row.id, Player.id != keep_row.id)
            .values(invited_by_id=keep_row.id)
        )
        if keep_row.invited_by_id == remove_row.id:
            keep_row.invited_by_id = None
        keep_row.is_admin = keep_row.is_admin or remove_row.is_admin
        db.execute(delete(RatingChange).where(RatingChange.player_id == remove_row.id))
        db.execute(delete(PlayerAward).where(PlayerAward.player_id == remove_row.id))
        players.anonymise(db, remove_row)
        db.flush()
        ledger.rebuild(db, settings)
