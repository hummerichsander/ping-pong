"""Database engine, declarative base, write lock, write transactions and session dependency."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import Request
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session

WRITE_LOCK = threading.Lock()


class Base(DeclarativeBase):
    """Declarative base of all models."""


def make_engine(url: str) -> Engine:
    """Create an engine; for SQLite, make the parent directory and set the pragmas on every connection."""
    parsed = make_url(url)
    is_sqlite = parsed.get_backend_name() == "sqlite"
    kwargs: dict = {}
    if is_sqlite:
        if parsed.database and parsed.database != ":memory:":
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_pragmas(dbapi_connection, _record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


@contextmanager
def write(db: Session) -> Iterator[None]:
    """Hold `WRITE_LOCK` and run one transaction on `db`; every service write goes through this.

    A transaction the caller already began (a read, say) is committed first, so the write starts on a fresh
    snapshot; with `expire_on_commit=False` the caller's objects stay usable. An exception rolls back.
    """
    with WRITE_LOCK:
        if db.in_transaction():
            db.commit()
        with db.begin():
            yield


def get_db(request: Request) -> Iterator[Session]:
    """Yield a session from the app's sessionmaker and close it afterwards."""
    with request.app.state.sessionmaker() as session:
        yield session
