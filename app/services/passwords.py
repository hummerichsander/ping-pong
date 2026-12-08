"""Passwords: length rules and Argon2id hashing. See docs/spec.md, Players and sign-in."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

PASSWORD_MIN, PASSWORD_MAX = 8, 256

# Argon2id with the library defaults. Looked up at call time, so tests can swap in a cheap hasher.
HASHER = PasswordHasher()


class PasswordError(ValueError):
    """A new password that doesn't meet the length rule."""


def check_new(password: str) -> str:
    """Return `password` unchanged if it has 8 to 256 characters (no trimming, no class rules); else raise."""
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise PasswordError(f"Use {PASSWORD_MIN} to {PASSWORD_MAX} characters.")
    return password


def hash_password(password: str) -> str:
    """The Argon2id hash of `password`, with its own salt and parameters."""
    return HASHER.hash(password)


def verify(hash_: str | None, password: str) -> bool:
    """True if `password` matches `hash_`; False for no hash, a wrong password or a non-hash string."""
    if hash_ is None:
        return False
    try:
        return HASHER.verify(hash_, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(hash_: str) -> bool:
    """True if `hash_` was made with weaker parameters than the current hasher uses."""
    return HASHER.check_needs_rehash(hash_)
