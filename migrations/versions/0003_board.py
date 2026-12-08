"""The "Up for a game?" board: posts, responses and the "how to reach me" line."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _foreign_keys(on: bool) -> None:
    """Switch SQLite's foreign-key checks; see 0002. Rebuilding `players` fails while rows point at it."""
    op.execute(f"PRAGMA foreign_keys={'ON' if on else 'OFF'}")


def _check_foreign_keys() -> None:
    broken = op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").all()
    if broken:
        raise RuntimeError(f"the migration left rows that break a foreign key: {broken[:3]}")


def upgrade() -> None:
    op.add_column("players", sa.Column("contact", sa.String(length=100), nullable=True))
    op.create_table(
        "game_posts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("player_id", sa.Integer(), nullable=False),
        sa.Column("starts_at", sa.DateTime(), nullable=True),
        sa.Column("ends_at", sa.DateTime(), nullable=False),
        sa.Column("note", sa.String(length=140), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("player_id", name="uq_game_posts_player"),
    )
    op.create_index("ix_game_posts_ends_at", "game_posts", ["ends_at"])
    op.create_table(
        "game_responses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("post_id", sa.Integer(), nullable=False),
        sa.Column("player_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("seen_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["post_id"], ["game_posts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("post_id", "player_id", name="uq_game_responses_post_player"),
    )


def downgrade() -> None:
    _foreign_keys(False)
    op.drop_table("game_responses")
    op.drop_table("game_posts")
    with op.batch_alter_table("players", recreate="always") as batch:
        batch.drop_column("contact")
    _check_foreign_keys()
    _foreign_keys(True)
