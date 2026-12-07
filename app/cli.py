"""Command line: `python -m app.cli seed [--reset] ...` and `python -m app.cli rebuild`."""

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings, get_settings
from app.db import WRITE_LOCK, Base, make_engine
from app.models import Match
from app.services import ledger, seed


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
    parser = argparse.ArgumentParser(
        prog="python -m app.cli", description="Spin Physics maintenance commands."
    )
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


if __name__ == "__main__":
    sys.exit(main())
