"""`python -m app.cli backup`: a consistent copy of the SQLite database."""

import sqlite3
import threading
import time

from app.cli import main
from app.models import Player
from tests.factories import make_player


def test_backup_copies_database(app, settings, tmp_path, capsys):
    with app.state.sessionmaker() as db:
        make_player(db, "Ada")
        db.commit()
    dest = tmp_path / "backups" / "x.db"
    assert main(["backup", str(dest)], settings=settings) == 0
    assert "Wrote" in capsys.readouterr().out
    with sqlite3.connect(dest) as conn:
        assert conn.execute("SELECT display_name FROM players").fetchall() == [("Ada",)]
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert not list(dest.parent.glob("*.partial"))


def test_backup_refuses_existing_dest_and_missing_source(settings, tmp_path, capsys):
    assert main(["backup", str(tmp_path / "x.db")], settings=settings) == 1  # no database yet
    assert "no database" in capsys.readouterr().err
    (tmp_path / "taken.db").write_text("x")
    sqlite3.connect(tmp_path / "test.db").close()
    assert main(["backup", str(tmp_path / "taken.db")], settings=settings) == 1
    assert "already exists" in capsys.readouterr().err
    assert (tmp_path / "taken.db").read_text() == "x"


def test_backup_rejects_other_databases(settings, tmp_path, capsys):
    settings.database_url = "postgresql://localhost/itp_open"
    assert main(["backup", str(tmp_path / "x.db")], settings=settings) == 1
    assert "SQLite" in capsys.readouterr().err


def test_backup_consistent(app, settings, tmp_path):
    """Backups taken while another thread keeps writing are always valid databases."""
    stop = threading.Event()
    written = []

    def writer():
        i = 0
        while not stop.is_set():
            with app.state.sessionmaker() as db:
                make_player(db, f"P{i}")
                db.commit()
            i += 1
            written.append(i)

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        while len(written) < 5:
            time.sleep(0.01)
        for n in range(5):
            dest = tmp_path / f"b{n}.db"
            assert main(["backup", str(dest)], settings=settings) == 0
            with sqlite3.connect(dest) as conn:
                assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                assert conn.execute("SELECT count(*) FROM players").fetchone()[0] >= 5
    finally:
        stop.set()
        thread.join()
    with app.state.sessionmaker() as db:
        assert db.query(Player).count() == len(written)
