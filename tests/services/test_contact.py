"""`players.update_contact`: the "how to reach me" line (Decision 51)."""

import pytest

from app.services import auth, players
from tests.factories import make_player


def test_contact_cleaned_and_limited(db):
    ada = make_player(db, "Ada")
    db.commit()
    assert players.update_contact(db, ada, "  Room\n 4.12 ").contact == "Room 4.12"
    assert players.update_contact(db, ada, "x" * 100).contact == "x" * 100
    with pytest.raises(auth.AuthError) as err:
        players.update_contact(db, ada, "x" * 101)
    assert err.value.field == "contact"
    db.expire_all()
    assert ada.contact == "x" * 100  # nothing saved by the refusal
    assert players.update_contact(db, ada, "   ").contact is None
    assert players.update_contact(db, ada, "").contact is None


def test_env_admin_may_set_contact(db):
    ada = make_player(db, "Ada", admin=True)
    db.commit()
    assert players.update_contact(db, ada, "Office 2.07").contact == "Office 2.07"
