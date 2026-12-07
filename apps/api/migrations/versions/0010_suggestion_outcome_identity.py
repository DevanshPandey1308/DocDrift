"""Associate fix decisions with exact published suggestions."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_suggestion_outcome_identity"
down_revision = "0009_dashboard_auth_suggestions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_suggestion_feedback_identity",
        "published_suggestions",
        ["id", "finding_id", "run_id", "repository_id"],
    )
    op.add_column("feedback_events", sa.Column("suggestion_id", sa.Integer(), nullable=True))
    op.create_index("ix_feedback_events_suggestion_id", "feedback_events", ["suggestion_id"])
    op.create_foreign_key(
        "fk_feedback_suggestion_identity",
        "feedback_events",
        "published_suggestions",
        ["suggestion_id", "finding_id", "run_id", "repository_id"],
        ["id", "finding_id", "run_id", "repository_id"],
        ondelete="CASCADE",
    )
    op.execute(
        """
        WITH unique_suggestions AS (
            SELECT finding_id, run_id, repository_id, MIN(id) AS suggestion_id
            FROM published_suggestions
            WHERE publication_status = 'published'
            GROUP BY finding_id, run_id, repository_id
            HAVING COUNT(*) = 1
        )
        UPDATE feedback_events AS feedback
        SET suggestion_id = suggestion.suggestion_id
        FROM unique_suggestions AS suggestion
        WHERE feedback.category IN ('fix_accepted', 'fix_rejected')
          AND feedback.finding_id = suggestion.finding_id
          AND feedback.run_id = suggestion.run_id
          AND feedback.repository_id = suggestion.repository_id
        """
    )


def downgrade() -> None:
    op.drop_constraint("fk_feedback_suggestion_identity", "feedback_events", type_="foreignkey")
    op.drop_index("ix_feedback_events_suggestion_id", table_name="feedback_events")
    op.drop_column("feedback_events", "suggestion_id")
    op.drop_constraint(
        "uq_suggestion_feedback_identity", "published_suggestions", type_="unique"
    )
