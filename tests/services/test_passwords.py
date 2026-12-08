import pytest
from argon2 import PasswordHasher

from app.services import passwords


def test_hash_is_argon2id_and_salted():
    first = passwords.hash_password("correct horse")
    assert first.startswith("$argon2id$")
    assert first != passwords.hash_password("correct horse")


def test_verify_roundtrip():
    hashed = passwords.hash_password("correct horse")
    assert passwords.verify(hashed, "correct horse") is True


@pytest.mark.parametrize("hash_", ["right", None, "not a hash", "", "$argon2id$garbage"])
def test_verify_wrong_none_and_garbage(hash_):
    if hash_ == "right":
        hash_ = passwords.hash_password("correct horse")
        assert passwords.verify(hash_, "wrong horse") is False
    else:
        assert passwords.verify(hash_, "correct horse") is False


@pytest.mark.parametrize(
    ("password", "ok"),
    [("a" * 7, False), ("a" * 8, True), ("a" * 256, True), ("a" * 257, False), ("", False)],
)
def test_password_length(password, ok):
    if ok:
        assert passwords.check_new(password) == password
    else:
        with pytest.raises(passwords.PasswordError, match="Use 8 to 256 characters"):
            passwords.check_new(password)


def test_spaces_are_kept():
    assert passwords.check_new("  spaced out  ") == "  spaced out  "
    hashed = passwords.hash_password("  spaced out  ")
    assert passwords.verify(hashed, "  spaced out  ")
    assert not passwords.verify(hashed, "spaced out")


def test_needs_rehash(monkeypatch):
    weak = passwords.hash_password("correct horse")  # the cheap test hasher
    monkeypatch.setattr(passwords, "HASHER", PasswordHasher())  # the real defaults
    assert passwords.needs_rehash(weak) is True
    assert passwords.needs_rehash(passwords.hash_password("correct horse")) is False
