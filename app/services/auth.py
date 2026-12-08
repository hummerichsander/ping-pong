"""Sign-in: email checks, rate limiting, one-time link tokens and onboarding."""

import hashlib
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import timedelta
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import db as appdb
from app.config import Settings
from app.models import LoginToken, Player
from app.timeutil import utcnow

AVATAR_COLORS = ("orange", "cream", "mint", "sky", "lilac", "rose", "lemon", "ink")
AVATAR_FACES = ("happy", "grin", "wink", "cool", "focused", "sleepy", "surprised", "smug")
NAME_MIN, NAME_MAX = 2, 24
LINK_MINUTES = 30
LINK_TTL = timedelta(minutes=LINK_MINUTES)
LINK_WINDOW_S = 15 * 60
LINKS_PER_EMAIL = 3
LINKS_PER_IP = 10

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(ValueError):
    """A refused sign-in step; the message is meant for the person who asked."""


def normalize_email(email: str) -> str:
    """Trim and lower-case an email address."""
    return email.strip().lower()


def valid_email(email: str) -> bool:
    """Whether `email` (already normalised) looks like an address and fits the column."""
    return len(email) <= 254 and _EMAIL_RE.match(email) is not None


def email_allowed(email: str, domains: list[str]) -> bool:
    """Whether the address's domain is one of `domains` or a subdomain of one; no domains allows all."""
    if not domains:
        return True
    domain = normalize_email(email).rpartition("@")[2]
    return any(domain == d or domain.endswith("." + d) for d in domains)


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


def create_token(db: Session, email: str, ttl: timedelta, created_by: Player | None = None) -> str:
    """Store a sign-in token for `email` (only its SHA-256) and return the raw token for the link."""
    raw = secrets.token_urlsafe(32)
    with appdb.write(db):
        db.add(
            LoginToken(
                token_hash=_hash(raw),
                email=normalize_email(email),
                expires_at=utcnow() + ttl,
                created_by_id=created_by.id if created_by else None,
            )
        )
    return raw


def peek_token(db: Session, raw: str) -> str | None:
    """The email a token would sign in, without using it up; None when unknown, used or expired."""
    token = db.scalar(select(LoginToken).where(LoginToken.token_hash == _hash(raw)))
    if token is None or token.used_at is not None or token.expires_at <= utcnow():
        return None
    return token.email


def consume_token(db: Session, raw: str) -> str | None:
    """Use a token up and return its email; None when it is unknown, already used or expired."""
    with appdb.write(db):
        token = db.scalar(select(LoginToken).where(LoginToken.token_hash == _hash(raw)))
        now = utcnow()
        if token is None or token.used_at is not None or token.expires_at <= now:
            return None
        token.used_at = now
        return token.email


def login_url(settings: Settings, raw: str, next_url: str | None = None) -> str:
    """The emailed link: `BASE_URL` (with any sub-path) plus the confirm page and the token."""
    url = f"{settings.base_url.rstrip('/')}/auth/confirm?token={raw}"
    target = safe_next(next_url)
    if target != "/":
        url += f"&next={quote(target, safe='/')}"
    return url


def find_player(db: Session, email: str) -> Player | None:
    """The live (not deleted) player with this email, if any."""
    return db.scalar(
        select(Player).where(Player.email == normalize_email(email), Player.deleted_at.is_(None))
    )


def record_login(db: Session, player: Player) -> None:
    """Stamp the player's last sign-in."""
    with appdb.write(db):
        player.last_login_at = utcnow()


def clean_name(name: str) -> str:
    """Trim and collapse spaces; raises `AuthError` unless the result has 2–24 characters."""
    cleaned = " ".join(name.split())
    if not NAME_MIN <= len(cleaned) <= NAME_MAX:
        raise AuthError(f"Pick a name with {NAME_MIN} to {NAME_MAX} characters.")
    return cleaned


def onboard(db: Session, email: str, name: str, color: str, face: str) -> Player:
    """Create the player for a first sign-in; names are unique ignoring case."""
    display_name = clean_name(name)
    if color not in AVATAR_COLORS or face not in AVATAR_FACES:
        raise AuthError("Pick a ball colour and a face.")
    email = normalize_email(email)
    name_key = display_name.lower()
    try:
        with appdb.write(db):
            if db.scalar(select(Player.id).where(Player.name_key == name_key)):
                raise AuthError("That name is taken. Pick another one.")
            if db.scalar(select(Player.id).where(Player.email == email)):
                raise AuthError("This email already has an account. Sign in instead.")
            player = Player(
                email=email,
                display_name=display_name,
                name_key=name_key,
                avatar_color=color,
                avatar_face=face,
                last_login_at=utcnow(),
            )
            db.add(player)
            db.flush()
    except IntegrityError as err:
        raise AuthError("That name or email is already taken.") from err
    return player
