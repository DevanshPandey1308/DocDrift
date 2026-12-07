"""Record repository visibility for credential-safe private checkout."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012_private_repository_checkout"
down_revision = "0011_verified_suggestion_preview"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "repositories",
        sa.Column("is_private", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("repositories", "is_private")
