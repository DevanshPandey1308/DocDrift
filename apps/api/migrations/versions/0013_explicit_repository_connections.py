"""Persist each user's explicit DocDrift monitoring selection."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013_explicit_repository_connections"
down_revision = "0012_private_repository_checkout"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No backfill: GitHub App authorization alone must not opt repositories into monitoring.
    op.create_table(
        "repository_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("github_user_id", sa.BigInteger(), nullable=False),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("github_user_id", "repository_id", name="uq_repository_connection_user_repo"),
    )
    op.create_index(
        "ix_repository_connections_github_user_id",
        "repository_connections",
        ["github_user_id"],
    )
    op.create_index(
        "ix_repository_connections_repository_id",
        "repository_connections",
        ["repository_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_repository_connections_repository_id", table_name="repository_connections")
    op.drop_index("ix_repository_connections_github_user_id", table_name="repository_connections")
    op.drop_table("repository_connections")
