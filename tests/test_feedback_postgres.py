"""Opt-in API/PostgreSQL feedback integration tests for an isolated test database."""

from __future__ import annotations

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Self
from unittest.mock import patch
from uuid import uuid4

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from docdrift_api.config import Settings
from docdrift_api.dashboard import _digest
from docdrift_api.main import create_app
from docdrift_api.models import (
    AnalysisFinding,
    DashboardSession,
    Installation,
    PublishedSuggestion,
    Repository,
    RepositoryConnection,
    Run,
    RunStatus,
)
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


class _GitHubResponse:
    def __init__(self, status_code: int, body: object) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> object:
        return self._body


class _GitHubClient:
    repository_id = 0
    full_name = ""

    def __init__(self, *_: object, **__: object) -> None:
        pass

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get(self, url: str, *_: object, **__: object) -> _GitHubResponse:
        if url.endswith("/user/repos"):
            return _GitHubResponse(200, [{
                "id": self.repository_id,
                "full_name": self.full_name,
                "private": True,
            }])
        if url.endswith("/user/installations"):
            return _GitHubResponse(200, {
                "total_count": 1,
                "installations": [{"id": self.repository_id + 1}],
            })
        if url.endswith("/installation/repositories"):
            return _GitHubResponse(200, {
                "total_count": 1,
                "repositories": [{
                    "id": self.repository_id,
                    "full_name": self.full_name,
                    "private": True,
                }],
            })
        raise AssertionError(f"Unexpected GitHub GET: {url}")

    async def post(self, url: str, *_: object, **__: object) -> _GitHubResponse:
        if "/app/installations/" in url and url.endswith("/access_tokens"):
            return _GitHubResponse(201, {"token": "isolated-installation-token"})
        raise AssertionError(f"Unexpected GitHub POST: {url}")


@unittest.skipUnless(os.getenv("DOCDRIFT_TEST_DATABASE_URL"), "requires an isolated PostgreSQL test database")
class FeedbackPostgresIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database_url = os.environ["DOCDRIFT_TEST_DATABASE_URL"]
        self.key = Fernet.generate_key().decode("ascii")
        self.session_token = f"test-session-{uuid4()}"
        self.csrf_token = f"test-csrf-{uuid4()}"
        self.request_prefix = uuid4().hex
        self.repository_name = f"docdrift-test/feedback-{uuid4().hex}"
        self.github_repository_id = int(uuid4().int % 1_000_000_000_000)
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        app_private_key = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        self.app = create_app(Settings(
            database_url=self.database_url,
            dashboard_session_encryption_key=self.key,
            dashboard_cookie_secure=False,
            github_app_id="123",
            github_app_private_key=app_private_key,
        ))
        self.repository_id = 0
        self.run_id = 0
        self.finding_id = 0
        self.suggestion_ids: list[int] = []

        engine = create_async_engine(self.database_url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session, session.begin():
            installation = Installation(github_installation_id=self.github_repository_id + 1)
            repository = Repository(
                installation=installation,
                github_repository_id=self.github_repository_id,
                full_name=self.repository_name,
            )
            run = Run(
                repository=repository,
                pull_request_number=1,
                head_sha=uuid4().hex,
                base_sha=None,
                status=RunStatus.COMPLETED,
                publication_status="published",
            )
            finding = AnalysisFinding(
                run=run,
                claim_id=uuid4().hex,
                claim_type="default_value",
                subject="timeout",
                expected={"value": 60},
                claim_text="Default timeout is 60 seconds.",
                document_path="docs/README.md",
                document_line=1,
                span_start=0,
                span_end=0,
                verdict="false",
                explanation="Isolated feedback integration fixture.",
                verification_method="deterministic",
                deterministic=True,
                evidence=[],
            )
            session.add(run)
            session.add(finding)
            await session.flush()
            session.add(RepositoryConnection(
                github_user_id=900001,
                repository_id=repository.id,
            ))
            for index in range(3):
                session.add(PublishedSuggestion(
                    finding_id=finding.id,
                    run_id=run.id,
                    repository_id=repository.id,
                    head_sha=run.head_sha,
                    document_path="docs/README.md",
                    document_line=index + 1,
                    change_fingerprint=f"{index:064x}",
                    publication_status="published",
                    github_comment_id=10_000 + index,
                    published_at=datetime.now(UTC),
                    original_text="Before correction." if index == 0 else None,
                    replacement_text="After correction." if index == 0 else None,
                ))
            session.add(DashboardSession(
                token_hash=_digest(self.session_token),
                github_user_id=900001,
                github_login="isolated-feedback-test",
                encrypted_access_token=Fernet(self.key.encode()).encrypt(b"test-token").decode(),
                csrf_token_hash=_digest(self.csrf_token),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            ))
            await session.flush()
            self.repository_id = repository.id
            self.run_id = run.id
            self.finding_id = finding.id
            self.suggestion_ids = list((await session.scalars(
                select(PublishedSuggestion.id)
                .where(PublishedSuggestion.run_id == run.id)
                .order_by(PublishedSuggestion.document_line)
            )).all())
        await engine.dispose()
        _GitHubClient.repository_id = self.github_repository_id
        _GitHubClient.full_name = self.repository_name

    async def asyncTearDown(self) -> None:
        engine = create_async_engine(self.database_url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session, session.begin():
            installation_id = await session.scalar(
                select(Repository.installation_id).where(Repository.id == self.repository_id)
            )
            await session.execute(delete(Repository).where(Repository.id == self.repository_id))
            if installation_id is not None:
                await session.execute(delete(Installation).where(Installation.id == installation_id))
        await engine.dispose()

    def _client(self) -> TestClient:
        client = TestClient(self.app)
        client.cookies.set("docdrift_session", self.session_token)
        client.cookies.set("docdrift_csrf", self.csrf_token)
        return client

    def _post_suggestion(self, client: TestClient, suggestion_id: int, category: str, key: str):
        return client.post(
            f"/suggestions/{suggestion_id}/feedback",
            json={"category": category, "idempotency_key": key},
            headers={"X-CSRF-Token": self.csrf_token},
        )

    def _metrics(self, client: TestClient) -> dict[str, object]:
        response = client.get(f"/repositories/{self.repository_id}/feedback/metrics")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _with_github_auth(self):
        return patch.object(self.app.state, "github_http_client_factory", _GitHubClient)

    async def test_decision_transitions_repeats_pending_and_false_positive_metrics(self) -> None:
        with self._with_github_auth(), TestClient(self.app) as client:
            client.cookies.set("docdrift_session", self.session_token)
            client.cookies.set("docdrift_csrf", self.csrf_token)

            accepted = self._post_suggestion(client, self.suggestion_ids[0], "fix_accepted", f"{self.request_prefix}-accept-1")
            self.assertEqual(accepted.status_code, 200, accepted.text)
            self.assertEqual(accepted.json()["suggestion_id"], self.suggestion_ids[0])
            metrics = self._metrics(client)
            self.assertEqual((metrics["accepted_fixes"], metrics["rejected_fixes"], metrics["pending_suggestions"]), (1, 0, 2))
            self.assertEqual(metrics["acceptance_rate"], 1.0)

            repeated = self._post_suggestion(client, self.suggestion_ids[0], "fix_accepted", f"{self.request_prefix}-accept-2")
            self.assertEqual(repeated.status_code, 200)
            self.assertEqual(self._metrics(client)["accepted_fixes"], 1)

            rejected = self._post_suggestion(client, self.suggestion_ids[0], "fix_rejected", f"{self.request_prefix}-reject-1")
            self.assertEqual(rejected.status_code, 200)
            self.assertEqual((self._metrics(client)["accepted_fixes"], self._metrics(client)["rejected_fixes"]), (0, 1))
            accepted_again = self._post_suggestion(client, self.suggestion_ids[0], "fix_accepted", f"{self.request_prefix}-accept-3")
            self.assertEqual(accepted_again.status_code, 200)
            self.assertEqual((self._metrics(client)["accepted_fixes"], self._metrics(client)["rejected_fixes"]), (1, 0))

            self.assertEqual(self._post_suggestion(client, self.suggestion_ids[1], "fix_rejected", f"{self.request_prefix}-reject-2").status_code, 200)
            false_positive = client.post(
                f"/findings/{self.finding_id}/feedback",
                json={"category": "false_positive", "idempotency_key": f"{self.request_prefix}-fp-1"},
                headers={"X-CSRF-Token": self.csrf_token},
            )
            self.assertEqual(false_positive.status_code, 200, false_positive.text)
            client.post(
                f"/findings/{self.finding_id}/feedback",
                json={"category": "false_positive", "idempotency_key": f"{self.request_prefix}-fp-2"},
                headers={"X-CSRF-Token": self.csrf_token},
            )
            metrics = self._metrics(client)
            self.assertEqual((metrics["accepted_fixes"], metrics["rejected_fixes"]), (1, 1))
            self.assertEqual((metrics["false_positives"], metrics["pending_suggestions"]), (1, 1))
            self.assertEqual((metrics["numerator"], metrics["denominator"], metrics["acceptance_rate"]), (1, 2, 0.5))

            history = client.get(f"/runs/{accepted.json()['run_id']}/feedback")
            self.assertEqual(history.status_code, 200)
            self.assertEqual(len(history.json()["items"]), 7)
            self.assertEqual(history.json()["items"][0]["suggestion_id"], self.suggestion_ids[0])

    async def test_concurrent_duplicate_submission_is_idempotent_and_unauthorized_is_rejected(self) -> None:
        with self._with_github_auth(), TestClient(self.app) as client:
            client.cookies.set("docdrift_session", self.session_token)
            client.cookies.set("docdrift_csrf", self.csrf_token)
            with ThreadPoolExecutor(max_workers=2) as executor:
                responses = list(executor.map(
                    lambda _: self._post_suggestion(client, self.suggestion_ids[2], "fix_accepted", f"{self.request_prefix}-same-request-key"),
                    range(2),
                ))
            self.assertEqual([response.status_code for response in responses], [200, 200])
            self.assertEqual(responses[0].json()["id"], responses[1].json()["id"])
            self.assertEqual(self._metrics(client)["accepted_fixes"], 1)
            unauthenticated = TestClient(self.app)
            self.assertEqual(unauthenticated.get(f"/repositories/{self.repository_id}/feedback/metrics").status_code, 401)
            self.assertEqual(unauthenticated.post(
                f"/suggestions/{self.suggestion_ids[2]}/feedback",
                json={"category": "fix_accepted", "idempotency_key": f"{self.request_prefix}-no-session"},
            ).status_code, 403)
            unauthenticated.close()

    async def test_pending_and_zero_decision_rate(self) -> None:
        with self._with_github_auth(), TestClient(self.app) as client:
            client.cookies.set("docdrift_session", self.session_token)
            client.cookies.set("docdrift_csrf", self.csrf_token)
            metrics = self._metrics(client)
            self.assertEqual((metrics["accepted_fixes"], metrics["rejected_fixes"], metrics["pending_suggestions"]), (0, 0, 3))
            self.assertIsNone(metrics["acceptance_rate"])

    async def test_run_detail_authorizes_preview_and_keeps_historical_preview_nullable(self) -> None:
        with self._with_github_auth(), TestClient(self.app) as client:
            client.cookies.set("docdrift_session", self.session_token)
            response = client.get(f"/runs/{self.run_id}")
            self.assertEqual(response.status_code, 200, response.text)
            suggestions = response.json()["findings"][0]["suggestions"]
            self.assertEqual((suggestions[0]["original_text"], suggestions[0]["replacement_text"]),
                             ("Before correction.", "After correction."))
            self.assertEqual((suggestions[1]["original_text"], suggestions[1]["replacement_text"]),
                             (None, None))
            self.assertEqual((suggestions[2]["original_text"], suggestions[2]["replacement_text"]),
                             (None, None))

        unauthenticated = TestClient(self.app)
        self.assertEqual(unauthenticated.get(f"/runs/{self.run_id}").status_code, 401)
        unauthenticated.close()


if __name__ == "__main__":
    unittest.main()
