"""Accounts without email: passwords, stored admins, invites and tokens, admin decisions, seen matches."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _foreign_keys(on: bool) -> None:
    """Switch SQLite's foreign-key checks. Rebuilding `players` or `matches` drops the old table, which fails
    while rows in other tables point at it. The pragma only works outside a transaction, and pysqlite starts
    none before the first INSERT, UPDATE or DELETE, so this runs first and the check runs last."""
    op.execute(f"PRAGMA foreign_keys={'ON' if on else 'OFF'}")


def _check_foreign_keys() -> None:
    broken = op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").all()
    if broken:
        raise RuntimeError(f"the migration left rows that break a foreign key: {broken[:3]}")


def upgrade() -> None:
    _foreign_keys(False)
    with op.batch_alter_table("players", recreate="always") as batch:
        batch.drop_column("email")
        batch.add_column(sa.Column("password_hash", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("is_admin", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.add_column(sa.Column("invited_by_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_players_invited_by_id", "players", ["invited_by_id"], ["id"])

    op.drop_table("login_tokens")
    op.create_table(
        "tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("plain", sa.String(length=64), nullable=True),
        sa.Column("player_id", sa.Integer(), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("kind IN ('poster', 'invite', 'reset')", name="ck_tokens_kind"),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["created_by_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
        sqlite_autoincrement=True,
    )

    with op.batch_alter_table("matches") as batch:
        batch.add_column(sa.Column("admin_decided", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.add_column(sa.Column("opponent_seen_at", sa.DateTime(), nullable=True))
    # Backfill from the inference `services.matches.decided_by_admin` made before the flag existed: any
    # recorded status change other than the opponent's dispute or the reporter's withdrawal was an admin's.
    op.execute(
        "UPDATE matches SET admin_decided = 1 WHERE status_changed_at IS NOT NULL"
        " AND NOT (status = 'disputed' AND COALESCE(status_changed_by_id = opponent_id, 0))"
        " AND NOT (status = 'void' AND COALESCE(status_changed_by_id = reporter_id, 0))"
    )
    _check_foreign_keys()
    _foreign_keys(True)


def downgrade() -> None:
    _foreign_keys(False)
    with op.batch_alter_table("matches") as batch:
        batch.drop_column("opponent_seen_at")
        batch.drop_column("admin_decided")

    op.drop_table("tokens")
    op.create_table(
        "login_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["created_by_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )

    with op.batch_alter_table("players", recreate="always") as batch:
        batch.drop_constraint("fk_players_invited_by_id", type_="foreignkey")
        batch.drop_column("invited_by_id")
        batch.drop_column("is_admin")
        batch.drop_column("password_hash")
        batch.add_column(sa.Column("email", sa.String(length=254), nullable=True))
        batch.create_unique_constraint("uq_players_email", ["email"])
    _check_foreign_keys()
    _foreign_keys(True)
