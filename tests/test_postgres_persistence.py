from __future__ import annotations

import os
import unittest
import uuid
from dataclasses import replace

from docdrift_api.database import normalize_async_database_url
from docdrift_api.models import (
    AnalysisFinding,
    Installation,
    PublishedSuggestion,
    Repository,
    Run,
    RunStatus,
    WebhookDelivery,
)
from docdrift_api.persistence import PullRequestRecord, persist_pull_request
from docdrift_core.models import Claim, ClaimType, Evidence, Finding, Verdict
from docdrift_core.patches import create_span_patch
from docdrift_worker.fix_delivery import FixDeliveryDecision, FixDeliveryMode, FixDeliveryStatus
from docdrift_worker.fix_integration import VerifiedFixSuggestion
from docdrift_worker.github import GitHubPublicationError
from docdrift_worker.pipeline import _persist_findings_and_complete
from docdrift_worker.publication import PublicationInput, _record_published_suggestion
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DATABASE_URL = os.getenv("DOCDRIFT_TEST_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "DOCDRIFT_TEST_DATABASE_URL is not configured")
class PostgreSQLPersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        assert DATABASE_URL is not None
        self.engine = create_async_engine(normalize_async_database_url(DATABASE_URL))
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        suffix = uuid.uuid4().hex
        self.delivery_ids = [f"test-{suffix}-{i}" for i in range(3)]
        self.repository_name = f"docdrift-tests/{suffix}"
        self.repository_id = int(suffix[:10], 16)
        self.installation_id = int(suffix[10:20], 16)

    async def asyncTearDown(self) -> None:
        async with self.sessions() as session, session.begin():
            await session.execute(
                delete(WebhookDelivery).where(WebhookDelivery.delivery_id.in_(self.delivery_ids))
            )
            await session.execute(
                delete(Repository).where(Repository.full_name == self.repository_name)
            )
            await session.execute(
                delete(Installation).where(
                    Installation.github_installation_id == self.installation_id
                )
            )
        await self.engine.dispose()

    async def test_delivery_and_logical_run_idempotency(self) -> None:
        record = PullRequestRecord(
            repository_full_name=self.repository_name,
            github_repository_id=self.repository_id,
            installation_id=self.installation_id,
            pull_request_number=1,
            head_sha="a" * 40,
        )
        first = await persist_pull_request(
            self.sessions, delivery_id=self.delivery_ids[0], pull_request=record
        )
        repeated_delivery = await persist_pull_request(
            self.sessions, delivery_id=self.delivery_ids[0], pull_request=record
        )
        new_delivery_same_head = await persist_pull_request(
            self.sessions, delivery_id=self.delivery_ids[1], pull_request=record
        )
        new_head = await persist_pull_request(
            self.sessions,
            delivery_id=self.delivery_ids[2],
            pull_request=PullRequestRecord(
                repository_full_name=self.repository_name,
                github_repository_id=self.repository_id,
                installation_id=self.installation_id,
                pull_request_number=1,
                head_sha="b" * 40,
            ),
        )

        self.assertFalse(first.duplicate_delivery)
        self.assertIsNotNone(first.run_id)
        self.assertTrue(repeated_delivery.duplicate_delivery)
        self.assertEqual(repeated_delivery.run_id, first.run_id)
        self.assertFalse(new_delivery_same_head.duplicate_delivery)
        self.assertFalse(new_head.duplicate_delivery)
        async with self.sessions() as session:
            deliveries = await session.scalar(
                select(func.count()).select_from(WebhookDelivery).where(
                    WebhookDelivery.delivery_id.in_(self.delivery_ids)
                )
            )
            repository_id = await session.scalar(
                select(Repository.id).where(Repository.full_name == self.repository_name)
            )
            runs = await session.scalar(
                select(func.count()).select_from(Run).where(Run.repository_id == repository_id)
            )
        self.assertEqual(deliveries, 3)
        self.assertEqual(runs, 2)

    async def test_failed_repository_identity_conflict_rolls_back_delivery(self) -> None:
        first = PullRequestRecord(
            repository_full_name=self.repository_name,
            github_repository_id=self.repository_id,
            installation_id=self.installation_id,
            pull_request_number=1,
            head_sha="a" * 40,
        )
        await persist_pull_request(self.sessions, delivery_id=self.delivery_ids[0], pull_request=first)

        conflicting = PullRequestRecord(
            repository_full_name=self.repository_name,
            github_repository_id=self.repository_id + 1,
            installation_id=self.installation_id,
            pull_request_number=1,
            head_sha="b" * 40,
        )
        with self.assertRaises(RuntimeError):
            await persist_pull_request(
                self.sessions, delivery_id=self.delivery_ids[1], pull_request=conflicting
            )

        async with self.sessions() as session:
            stored_delivery = await session.scalar(
                select(WebhookDelivery.id).where(
                    WebhookDelivery.delivery_id == self.delivery_ids[1]
                )
            )
            repository_id = await session.scalar(
                select(Repository.id).where(Repository.full_name == self.repository_name)
            )
            run_count = await session.scalar(
                select(func.count()).select_from(Run).where(Run.repository_id == repository_id)
            )
        self.assertIsNone(stored_delivery)
        self.assertEqual(run_count, 1)

    async def test_private_visibility_and_verified_preview_persist_with_full_identity(self) -> None:
        created = await persist_pull_request(
            self.sessions,
            delivery_id=self.delivery_ids[0],
            pull_request=PullRequestRecord(
                repository_full_name=self.repository_name,
                github_repository_id=self.repository_id,
                installation_id=self.installation_id,
                pull_request_number=1,
                head_sha="d" * 40,
                is_private=True,
            ),
        )
        assert created.run_id is not None
        finding = Finding(
            Claim(
                id="claim-preview-1", type=ClaimType.DEFAULT, subject="timeout", expected=30,
                text="The default timeout is 30 seconds.", document_path="docs/README.md",
                line=4, span_start=0, span_end=36,
            ),
            Verdict.FALSE,
            "The source sets 60.",
            (Evidence("src/api.py", 1, "def connect(timeout=60):"),),
            "static_python",
        )
        async with self.sessions() as session, session.begin():
            run = await session.scalar(select(Run).where(Run.id == created.run_id))
            assert run is not None
            run.status = RunStatus.RUNNING
        await _persist_findings_and_complete(self.sessions, created.run_id, [finding])
        async with self.sessions() as session, session.begin():
            persisted_finding = await session.scalar(
                select(AnalysisFinding).where(AnalysisFinding.run_id == created.run_id)
            )
            run = await session.scalar(select(Run).where(Run.id == created.run_id))
            repository = await session.scalar(
                select(Repository).where(Repository.full_name == self.repository_name)
            )
            assert persisted_finding is not None and run is not None and repository is not None
            repository_id = repository.id

        document = "Header\nLine two\nLine three\nThe default timeout is 30 seconds.\n"
        replacement = "The default timeout is 60 seconds."
        start = document.index(finding.claim.text)
        patch = create_span_patch(
            document,
            start_offset=start,
            end_offset=start + len(finding.claim.text),
            expected_original=finding.claim.text,
            replacement_text=replacement,
        )
        decision = FixDeliveryDecision(
            mode=FixDeliveryMode.INLINE_SUGGESTION,
            status=FixDeliveryStatus.READY,
            patch_delivery_eligible=True,
            patch=patch,
            document_path=finding.claim.document_path,
            document_line=finding.claim.line,
            head_sha="d" * 40,
            reason="verified for integration test",
        )
        suggestion = VerifiedFixSuggestion(
            decision=decision,
            claim_id=finding.claim.id,
            finding=finding,
            replacement_line=replacement,
        )
        prepared = PublicationInput(
            run_id=created.run_id,
            repository=self.repository_name,
            repository_id=repository_id,
            installation_id=self.installation_id,
            pull_request_number=1,
            head_sha="d" * 40,
            check_run_id=None,
            findings=(),
        )
        invalid_suggestion = replace(
            suggestion,
            decision=replace(decision, patch_delivery_eligible=False),
        )
        with self.assertRaises(GitHubPublicationError):
            await _record_published_suggestion(self.sessions, prepared, invalid_suggestion, 998)
        await _record_published_suggestion(self.sessions, prepared, suggestion, 999)

        async with self.sessions() as session:
            stored_repo = await session.scalar(
                select(Repository).where(Repository.full_name == self.repository_name)
            )
            stored = await session.scalar(
                select(PublishedSuggestion).where(PublishedSuggestion.github_comment_id == 999)
            )
        self.assertIsNotNone(stored_repo)
        self.assertTrue(stored_repo.is_private)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.original_text, "The default timeout is 30 seconds.")
        self.assertEqual(stored.replacement_text, "The default timeout is 60 seconds.")
        self.assertEqual(stored.head_sha, "d" * 40)

    async def test_findings_and_evidence_persist_once_with_completed_state(self) -> None:
        created = await persist_pull_request(
            self.sessions,
            delivery_id=self.delivery_ids[0],
            pull_request=PullRequestRecord(
                repository_full_name=self.repository_name,
                github_repository_id=self.repository_id,
                installation_id=self.installation_id,
                pull_request_number=1,
                head_sha="c" * 40,
            ),
        )
        assert created.run_id is not None
        finding = Finding(
            Claim(
                id="claim-test-1",
                type=ClaimType.DEFAULT,
                subject="timeout",
                expected=30,
                text="The default timeout is 30.",
                document_path="README.md",
                line=2,
                span_start=1,
                span_end=30,
            ),
            Verdict.FALSE,
            "Documented default does not match source.",
            (Evidence("src/api.py", 1, "def connect(timeout=60):"),),
            "static_python",
        )

        async with self.sessions() as session, session.begin():
            run = await session.scalar(select(Run).where(Run.id == created.run_id))
            assert run is not None
            run.status = RunStatus.RUNNING

        state = await _persist_findings_and_complete(self.sessions, created.run_id, [finding])
        self.assertEqual(state, RunStatus.COMPLETED.value)

        async with self.sessions() as session:
            stored = await session.scalar(
                select(AnalysisFinding).where(
                    AnalysisFinding.run_id == created.run_id,
                    AnalysisFinding.claim_id == "claim-test-1",
                )
            )
            run = await session.scalar(select(Run).where(Run.id == created.run_id))
            count = await session.scalar(
                select(func.count()).select_from(AnalysisFinding).where(
                    AnalysisFinding.run_id == created.run_id
                )
            )
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual(stored.verdict, Verdict.FALSE.value)
        self.assertEqual(stored.document_path, "README.md")
        self.assertEqual(stored.evidence, [
            {"path": "src/api.py", "line": 1, "snippet": "def connect(timeout=60):"}
        ])
        self.assertEqual(run.status, RunStatus.COMPLETED)
        self.assertEqual(count, 1)

        # A run re-entering RUNNING after an interrupted attempt replaces prior rows.
        async with self.sessions() as session, session.begin():
            run = await session.scalar(select(Run).where(Run.id == created.run_id))
            assert run is not None
            run.status = RunStatus.RUNNING
        state = await _persist_findings_and_complete(self.sessions, created.run_id, [finding])
        self.assertEqual(state, RunStatus.COMPLETED.value)
        async with self.sessions() as session:
            count = await session.scalar(
                select(func.count()).select_from(AnalysisFinding).where(
                    AnalysisFinding.run_id == created.run_id
                )
            )
        self.assertEqual(count, 1)

if __name__ == "__main__":
    unittest.main()
