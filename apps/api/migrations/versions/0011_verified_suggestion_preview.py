"""Persist before/after text for successfully published verified suggestions."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011_verified_suggestion_preview"
down_revision = "0010_suggestion_outcome_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "published_suggestions",
        sa.Column("original_text", sa.Text(), nullable=True),
    )
    op.add_column(
        "published_suggestions",
        sa.Column("replacement_text", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("published_suggestions", "replacement_text")
    op.drop_column("published_suggestions", "original_text")
