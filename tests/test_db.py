"""The write transaction helper."""

import pytest
from sqlalchemy import func, select

from app.db import WRITE_LOCK, write
from app.models import Player
from tests.factories import make_player


def test_write_holds_the_lock_and_commits(db):
    db.scalar(select(func.count()).select_from(Player))  # a read begins a transaction first
    with write(db):
        assert WRITE_LOCK.locked()
        make_player(db, "Ann")
    assert not WRITE_LOCK.locked() and not db.in_transaction()
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Player)) == 1


def test_write_rolls_back_on_error(db):
    with pytest.raises(RuntimeError), write(db):
        make_player(db, "Ann")
        raise RuntimeError
    assert not WRITE_LOCK.locked()
    assert db.scalar(select(func.count()).select_from(Player)) == 0
