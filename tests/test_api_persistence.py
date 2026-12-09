from __future__ import annotations

import unittest
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from docdrift_api.models import AnalysisFinding, Base, DeliveryStatus, FeedbackEvent, Run, RunStatus

ROOT = Path(__file__).resolve().parents[1]


class PersistenceSchemaTests(unittest.TestCase):
    def test_initial_metadata_has_required_tables_constraints_and_foreign_keys(self) -> None:
        self.assertEqual(
            set(Base.metadata.tables),
            {
                "installations",
                "repositories",
                "runs",
                "webhook_deliveries",
                "analysis_findings",
                "feedback_events",
                "dashboard_sessions",
                "published_suggestions",
                "repository_connections",
            },
        )
        installations = Base.metadata.tables["installations"]
        repositories = Base.metadata.tables["repositories"]
        runs = Base.metadata.tables["runs"]
        deliveries = Base.metadata.tables["webhook_deliveries"]
        findings = Base.metadata.tables["analysis_findings"]
        feedback = Base.metadata.tables["feedback_events"]
        suggestions = Base.metadata.tables["published_suggestions"]
        connections = Base.metadata.tables["repository_connections"]
        repositories = Base.metadata.tables["repositories"]

        self.assertIn("uq_installations_github_installation_id", {
            item.name for item in installations.constraints
        })
        self.assertIn("uq_repositories_full_name", {item.name for item in repositories.constraints})
        self.assertIn("uq_repositories_github_repository_id", {
            item.name for item in repositories.constraints
        })
        self.assertIn("uq_runs_pr_head", {item.name for item in runs.constraints})
        self.assertIn("uq_webhook_deliveries_delivery_id", {
            item.name for item in deliveries.constraints
        })
        self.assertIn("uq_analysis_findings_run_claim", {
            item.name for item in findings.constraints
        })
        self.assertIn("uq_feedback_source_event", {item.name for item in feedback.constraints})
        self.assertIn("fk_feedback_finding_run", {item.name for item in feedback.constraints})
        self.assertIn("fk_feedback_run_repository", {item.name for item in feedback.constraints})
        self.assertIn("uq_suggestion_identity", {item.name for item in suggestions.constraints})
        self.assertIn("fk_suggestion_finding_run", {item.name for item in suggestions.constraints})
        self.assertIn("fk_suggestion_run_repository", {item.name for item in suggestions.constraints})
        self.assertIn("uq_repository_connection_user_repo", {
            item.name for item in connections.constraints
        })
        self.assertEqual(connections.c.github_user_id.nullable, False)
        self.assertEqual(connections.c.repository_id.nullable, False)
        self.assertIn("repositories.id", {
            next(iter(column.foreign_keys)).target_fullname
            for column in connections.columns
            if column.foreign_keys
        })
        self.assertTrue(suggestions.c.original_text.nullable)
        self.assertTrue(suggestions.c.replacement_text.nullable)
        self.assertFalse(repositories.c.is_private.nullable)
        self.assertEqual(feedback.c.actor_github_user_id.nullable, True)
        self.assertEqual(findings.c.evidence.nullable, False)
        self.assertEqual(findings.c.verdict.nullable, False)
        self.assertEqual(runs.c.publication_status.nullable, False)
        self.assertEqual(runs.c.github_check_run_id.nullable, True)
        self.assertEqual(runs.c.base_sha.nullable, True)
        self.assertEqual(findings.c.ignored.nullable, False)
        self.assertEqual(findings.c.ignore_reason.nullable, True)
        self.assertEqual(runs.c.inline_min_severity.nullable, False)
        self.assertEqual(runs.c.max_inline_comments.nullable, False)
        self.assertEqual(findings.c.inline_comment_line.nullable, True)
        self.assertIn("installations.id", {
            next(iter(column.foreign_keys)).target_fullname
            for column in repositories.columns
            if column.foreign_keys
        })
        self.assertIn("repositories.id", {
            next(iter(column.foreign_keys)).target_fullname
            for column in runs.columns
            if column.foreign_keys
        })

    def test_new_run_status_is_pending_and_never_prematurely_completed(self) -> None:
        self.assertEqual(Run.__table__.c.status.default.arg, RunStatus.PENDING)
        self.assertEqual(Run.__table__.c.status.server_default.arg, RunStatus.PENDING.value)
        self.assertIn(RunStatus.COMPLETED, tuple(RunStatus))
        self.assertEqual(DeliveryStatus.ACCEPTED.value, "accepted")

    def test_alembic_has_initial_schema_and_worker_state_revisions(self) -> None:
        config = Config(str(ROOT / "apps/api/alembic.ini"))
        script = ScriptDirectory.from_config(config)
        revision = script.get_current_head()

        self.assertEqual(revision, "0013_repository_connections")
        self.assertIn(RunStatus.AWAITING_ANALYSIS, tuple(RunStatus))
        self.assertTrue((ROOT / "apps/api/migrations/env.py").is_file())
        self.assertEqual(AnalysisFinding.__tablename__, "analysis_findings")
        self.assertEqual(FeedbackEvent.__tablename__, "feedback_events")

    def test_alembic_revision_identifiers_fit_version_column(self) -> None:
        config = Config(str(ROOT / "apps/api/alembic.ini"))
        script = ScriptDirectory.from_config(config)

        oversized = [revision.revision for revision in script.walk_revisions() if len(revision.revision) > 32]
        self.assertEqual(oversized, [])


if __name__ == "__main__":
    unittest.main()
