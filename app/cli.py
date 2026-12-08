"""Command line: seed, rebuild, backup, poster-link, make-admin and reset-link; see `--help`."""

import argparse
import sqlite3
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.config import Settings, get_settings
from app.db import WRITE_LOCK, Base, make_engine, write
from app.models import Match
from app.services import auth, ledger, seed


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    """Run a subcommand and return the exit code; errors are printed to stderr."""
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        settings = settings or get_settings()
    except ValueError as err:
        print(f"Configuration error: {err}", file=sys.stderr)
        return 2
    try:
        return args.run(args, settings)
    except seed.SeedError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="ITP Open maintenance commands.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_seed = sub.add_parser("seed", help="fill the database with demo players and matches (development)")
    p_seed.add_argument("--reset", action="store_true", help="drop and recreate all tables first")
    p_seed.add_argument("--players", type=int, default=14)
    p_seed.add_argument("--matches", type=int, default=300)
    p_seed.add_argument("--seed", type=int, default=7, help="random seed; the same value gives the same data")
    p_seed.add_argument("--force", action="store_true", help="allow seeding when DEBUG is off")
    p_seed.set_defaults(run=_seed)

    p_rebuild = sub.add_parser("rebuild", help="replay all matches and rewrite ratings and awards")
    p_rebuild.set_defaults(run=_rebuild)

    p_backup = sub.add_parser(
        "backup", help="write a consistent copy of the SQLite database, even while the app runs"
    )
    p_backup.add_argument("dest", type=Path, help="the file to write; it must not exist yet")
    p_backup.set_defaults(run=_backup)

    p_poster = sub.add_parser(
        "poster-link", help="print the table poster's join link (how the first player joins)"
    )
    p_poster.add_argument(
        "--renew", action="store_true", help="replace the link; the old poster stops working"
    )
    p_poster.set_defaults(run=_poster_link)

    p_admin = sub.add_parser("make-admin", help="make a player an admin")
    p_admin.add_argument("name", help="the player's name, compared like at sign-in")
    p_admin.set_defaults(run=_make_admin)

    p_reset = sub.add_parser("reset-link", help="print a password reset link for a player")
    p_reset.add_argument("name", help="the player's name, compared like at sign-in")
    p_reset.add_argument("--days", type=int, default=7, help="how long the link works (default 7)")
    p_reset.set_defaults(run=_reset_link)
    return parser


def _seed(args: argparse.Namespace, settings: Settings) -> int:
    if not (settings.debug or args.force):
        print("error: seeding makes up players and matches; set DEBUG=1 or pass --force", file=sys.stderr)
        return 1
    engine = make_engine(settings.database_url)
    try:
        if args.reset:
            seed.reset_tables(engine)
        else:
            Base.metadata.create_all(engine)
        with sessionmaker(engine, expire_on_commit=False)() as db:
            result = seed.seed(db, settings, players=args.players, matches=args.matches, seed=args.seed)
    finally:
        engine.dispose()
    print(f"Seeded {result.players} players and {result.matches} matches into {settings.database_url}")
    return 0


def _rebuild(args: argparse.Namespace, settings: Settings) -> int:
    engine = make_engine(settings.database_url)
    try:
        with sessionmaker(engine, expire_on_commit=False)() as db, WRITE_LOCK, db.begin():
            ledger.rebuild(db, settings)
            replayed = db.scalar(select(func.count()).select_from(Match).where(Match.status == "active"))
    finally:
        engine.dispose()
    print(f"Replayed {replayed} matches")
    return 0


def _backup(args: argparse.Namespace, settings: Settings) -> int:
    """Copy the database with SQLite's online backup API, so a write in progress can't tear the copy."""
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        print("error: backup works on a SQLite file database only", file=sys.stderr)
        return 1
    source, dest = Path(url.database), args.dest
    if not source.is_file():
        print(f"error: no database at {source}", file=sys.stderr)
        return 1
    if dest.exists():
        print(f"error: {dest} already exists; choose a new name", file=sys.stderr)
        return 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    src = sqlite3.connect(source, timeout=30)
    dst = sqlite3.connect(partial)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
    except sqlite3.Error as err:
        dst.close()
        partial.unlink(missing_ok=True)
        print(f"error: backup failed: {err}", file=sys.stderr)
        return 1
    finally:
        src.close()
        dst.close()
    partial.replace(dest)
    print(f"Wrote {dest} ({dest.stat().st_size / 1024:.0f} KiB)")
    return 0


def _poster_link(args: argparse.Namespace, settings: Settings) -> int:
    engine = make_engine(settings.database_url)
    try:
        with sessionmaker(engine, expire_on_commit=False)() as db:
            raw = auth.renew_poster(db) if args.renew else auth.poster_token(db)
    finally:
        engine.dispose()
    print(auth.join_url(settings, raw))
    return 0


def _make_admin(args: argparse.Namespace, settings: Settings) -> int:
    engine = make_engine(settings.database_url)
    try:
        with sessionmaker(engine, expire_on_commit=False)() as db:
            player = auth.find_by_name(db, args.name)
            if player is None:
                print(f"error: no player named {args.name!r}", file=sys.stderr)
                return 1
            with write(db):
                player.is_admin = True
            name = player.display_name
    finally:
        engine.dispose()
    print(f"{name} is an admin")
    return 0


def _reset_link(args: argparse.Namespace, settings: Settings) -> int:
    if args.days < 1:
        print("error: --days must be at least 1", file=sys.stderr)
        return 1
    engine = make_engine(settings.database_url)
    try:
        with sessionmaker(engine, expire_on_commit=False)() as db:
            player = auth.find_by_name(db, args.name)
            if player is None:
                print(f"error: no player named {args.name!r}", file=sys.stderr)
                return 1
            if auth.is_env_admin(settings, player):
                print(
                    f"error: {player.display_name}'s password is set by ADMIN_PASSWORD; "
                    "change it and restart the app",
                    file=sys.stderr,
                )
                return 1
            raw = auth.create_reset(db, player, ttl=timedelta(days=args.days))
    finally:
        engine.dispose()
    print(auth.reset_url(settings, raw))
    return 0


if __name__ == "__main__":
    sys.exit(main())
