"""Sign-in: names and passwords, rate limiting, join tokens (poster and invites) and registration."""

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import db as appdb
from app.config import Settings
from app.models import Player, Token
from app.services import passwords
from app.timeutil import utcnow

AVATAR_COLORS = ("orange", "cream", "mint", "sky", "lilac", "rose", "lemon", "ink")
AVATAR_FACES = ("happy", "grin", "wink", "cool", "focused", "sleepy", "surprised", "smug")
NAME_MIN, NAME_MAX = 2, 24
FORMER_NAME = "Former player"
FAILS_PER_NAME, FAILS_PER_IP, FAIL_WINDOW_S = 5, 20, 900
INVITE_TTL = timedelta(minutes=15)
RESET_TTL = timedelta(days=7)
JOIN_PENDING_S = 3600


class AuthError(ValueError):
    """A refused sign-in step; the message is meant for the person who asked.

    `field` names the form field the message concerns (`"name"`, `"current"`, `"password"`, `"password2"`), or
    None.
    """

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


class WrongPasswordError(AuthError):
    """The current password given to change it is wrong (the guess `/me/password` rate-limits)."""


class JoinLinkError(AuthError):
    """The join link used for registration is gone (renewed poster, used invite)."""


def safe_next(value: str | None) -> str:
    """A redirect target that stays on this site: a path starting with one `/`, otherwise `/`."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        return "/"
    return value


class RateLimiter:
    """At most `limit` hits per key within `window_s` seconds, kept in memory."""

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit, self.window_s, self._clock = limit, window_s, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        """Count a hit for `key`; False (and not counted) when the key is over its limit."""
        now = self._clock()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window_s:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

    def blocked(self, key: str) -> bool:
        """Whether `key` is over its limit right now; adds no hit."""
        now = self._clock()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window_s:
                hits.popleft()
            return len(hits) >= self.limit

    def clear(self) -> None:
        """Forget all hits."""
        with self._lock:
            self._hits.clear()


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def is_admin(player: Player | None) -> bool:
    """Whether `player` is a live admin (the stored `is_admin` flag; a deleted player never is)."""
    return bool(player and player.is_admin and player.deleted_at is None)


def env_admin_key(settings: Settings) -> str | None:
    """The `name_key` of the admin set by `ADMIN_NAME` and `ADMIN_PASSWORD`, or None when they are unset."""
    return name_key(settings.admin_name) if settings.admin_name else None


def is_env_admin(settings: Settings, player: Player | None) -> bool:
    """Whether `player` is the live admin the server owns (same `name_key` as `ADMIN_NAME`)."""
    key = env_admin_key(settings)
    return bool(key and player and player.deleted_at is None and player.name_key == key)


def name_key(name: str) -> str:
    """The sign-in and uniqueness key of a name: spaces trimmed and collapsed, case ignored."""
    return " ".join(name.split()).lower()


def find_by_name(db: Session, name: str) -> Player | None:
    """The live (not deleted) player whose name matches `name` like `name_key`."""
    return db.scalar(select(Player).where(Player.name_key == name_key(name), Player.deleted_at.is_(None)))


def authenticate(db: Session, name: str, password: str) -> Player | None:
    """The player for this name and password, or None; no player, no password and a wrong one look alike.

    A good sign-in stamps `last_login_at` and upgrades an outdated hash, in one write.
    """
    player = find_by_name(db, name)
    if player is None or not passwords.verify(player.password_hash, password):
        return None
    with appdb.write(db):
        player.last_login_at = utcnow()
        if passwords.needs_rehash(player.password_hash):
            player.password_hash = passwords.hash_password(password)
    return player


def _new_token(
    db: Session,
    kind: str,
    *,
    expires_at: datetime | None = None,
    created_by: Player | None = None,
    player: Player | None = None,
    keep_plain: bool = False,
) -> str:
    """Store a token of `kind` (call inside `appdb.write`) and return the raw value."""
    raw = secrets.token_urlsafe(32)
    db.add(
        Token(
            kind=kind,
            token_hash=_hash(raw),
            plain=raw if keep_plain else None,
            player_id=player.id if player else None,
            created_by_id=created_by.id if created_by else None,
            expires_at=expires_at,
        )
    )
    return raw


def poster_token(db: Session, created_by: Player | None = None) -> str:
    """The table poster's token (readable, Decision 27); one is made when there is none."""
    with appdb.write(db):
        existing = db.scalar(select(Token.plain).where(Token.kind == "poster"))
        if existing:
            return existing
        return _new_token(db, "poster", created_by=created_by, keep_plain=True)


def renew_poster(db: Session, created_by: Player | None = None) -> str:
    """Replace the poster's token; the old poster stops working at once."""
    with appdb.write(db):
        db.execute(delete(Token).where(Token.kind == "poster"))
        return _new_token(db, "poster", created_by=created_by, keep_plain=True)


def create_invite(db: Session, inviter: Player) -> str:
    """A single-use invite from `inviter`, valid for `INVITE_TTL` from the scan (only its hash is kept)."""
    with appdb.write(db):
        return _new_token(db, "invite", expires_at=utcnow() + INVITE_TTL, created_by=inviter)


def create_reset(
    db: Session, player: Player, created_by: Player | None = None, ttl: timedelta = RESET_TTL
) -> str:
    """A single-use password reset link for `player`, valid for `ttl`; their older unused ones are deleted.

    Only the SHA-256 is stored; the raw token is returned once.
    """
    with appdb.write(db):
        db.execute(
            delete(Token).where(Token.kind == "reset", Token.player_id == player.id, Token.used_at.is_(None))
        )
        return _new_token(db, "reset", expires_at=utcnow() + ttl, created_by=created_by, player=player)


def reset_token(db: Session, raw: str) -> Token | None:
    """The unused, unexpired reset token for this raw value whose player is alive; nothing is used up."""
    if not raw:
        return None
    token = db.scalar(select(Token).where(Token.token_hash == _hash(raw), Token.kind == "reset"))
    if token is None or token.used_at is not None or token.expires_at <= utcnow():
        return None
    player = db.get(Player, token.player_id) if token.player_id else None
    return token if player is not None and player.deleted_at is None else None


def reset_password(db: Session, raw: str, password: str) -> Player:
    """Set a new password with a reset link and use the link up, in one write; `last_login_at` is stamped.

    Raises `AuthError` for a link that is unknown, used, expired or for a deleted player, and for a refused
    password; nothing changes then.
    """
    try:
        passwords.check_new(password)
    except passwords.PasswordError as err:
        raise AuthError(str(err), "password") from err
    with appdb.write(db):
        token = reset_token(db, raw)
        if token is None:
            raise AuthError("This link doesn't work any more.")
        player = db.get(Player, token.player_id)
        now = utcnow()
        player.password_hash = passwords.hash_password(password)
        player.last_login_at = now
        token.used_at = now
    return player


def change_password(db: Session, player: Player, current: str, new: str) -> None:
    """Replace `player`'s password.

    Raises `WrongPasswordError` unless `current` is right, and `AuthError` unless `new` is acceptable.
    """
    if not passwords.verify(player.password_hash, current):
        raise WrongPasswordError("Your current password is wrong.", "current")
    try:
        passwords.check_new(new)
    except passwords.PasswordError as err:
        raise AuthError(str(err), "password") from err
    with appdb.write(db):
        player.password_hash = passwords.hash_password(new)


def reset_url(settings: Settings, raw: str) -> str:
    """The absolute reset link: `BASE_URL` (with any sub-path) plus `/auth/reset?t=…`."""
    return f"{settings.base_url.rstrip('/')}/auth/reset?t={raw}"


def _joinable(token: Token | None, *, check_expiry: bool = True) -> Token | None:
    """`token` if it is a poster or an unused invite, unexpired unless `check_expiry` is False."""
    if token is None or token.kind not in ("poster", "invite"):
        return None
    if token.kind == "invite" and (
        token.used_at is not None or (check_expiry and token.expires_at <= utcnow())
    ):
        return None
    return token


def join_token(db: Session, raw: str) -> Token | None:
    """The poster or the unused, unexpired invite for this raw token; nothing is used up."""
    if not raw:
        return None
    return _joinable(db.scalar(select(Token).where(Token.token_hash == _hash(raw))))


def join_token_by_id(db: Session, token_id: int) -> Token | None:
    """The poster or unused invite with the id kept in the session after the scan. An invite's 15 minutes
    were checked at the scan and aren't checked again, so a slow or reopened form still works."""
    return _joinable(db.get(Token, token_id), check_expiry=False)


def join_url(settings: Settings, raw: str) -> str:
    """The absolute link a QR code holds: `BASE_URL` (with any sub-path) plus `/join?t=…`."""
    return f"{settings.base_url.rstrip('/')}/join?t={raw}"


def clean_name(name: str) -> str:
    """Trim and collapse spaces; raises `AuthError` unless the result has 2–24 characters."""
    cleaned = " ".join(name.split())
    if not NAME_MIN <= len(cleaned) <= NAME_MAX:
        raise AuthError(f"Pick a name with {NAME_MIN} to {NAME_MAX} characters.", "name")
    return cleaned


def register(db: Session, token_id: int, name: str, password: str, color: str, face: str) -> Player:
    """Create the player for a join link, in one write; an invite is used up in the same transaction.

    The token must still exist (a renewed poster is gone) and an invite must be unused; its 15 minutes were
    checked when it was scanned. Raises `JoinLinkError` for a dead token and `AuthError` for a refused name,
    password, colour or face; nothing changes then.
    """
    display_name = clean_name(name)
    key = name_key(display_name)
    if color not in AVATAR_COLORS or face not in AVATAR_FACES:
        raise AuthError("Pick a ball colour and a face.")
    try:
        passwords.check_new(password)
    except passwords.PasswordError as err:
        raise AuthError(str(err), "password") from err
    taken = AuthError("That name is taken. Pick another one.", "name")
    try:
        with appdb.write(db):
            token = join_token_by_id(db, token_id)
            if token is None:
                raise JoinLinkError("This link doesn't work any more.")
            if key == FORMER_NAME.lower() or db.scalar(select(Player.id).where(Player.name_key == key)):
                raise taken
            now = utcnow()
            player = Player(
                display_name=display_name,
                name_key=key,
                avatar_color=color,
                avatar_face=face,
                password_hash=passwords.hash_password(password),
                invited_by_id=token.created_by_id if token.kind == "invite" else None,
                last_login_at=now,
            )
            db.add(player)
            if token.kind == "invite":
                token.used_at = now
            db.flush()
    except IntegrityError as err:
        raise taken from err
    return player
