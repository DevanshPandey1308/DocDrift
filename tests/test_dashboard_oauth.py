from __future__ import annotations

import unittest
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Self
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.fernet import Fernet
from docdrift_api.config import Settings
from docdrift_api.dashboard import _digest
from docdrift_api.main import _redact_oauth_callback_query, create_app
from docdrift_api.models import DashboardSession
from fastapi.testclient import TestClient


class _Transaction:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class _Session:
    def __init__(self, records: list[DashboardSession]) -> None:
        self.records = records

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> _Transaction:
        return _Transaction()

    def add(self, record: DashboardSession) -> None:
        self.records.append(record)

    async def scalar(self, _statement: object) -> DashboardSession | None:
        return self.records[-1] if self.records else None


class _LogoutSession:
    def __init__(self, record: DashboardSession | None) -> None:
        self.record = record
        self.deleted: list[DashboardSession] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> _Transaction:
        return _Transaction()

    async def scalar(self, _statement: object) -> DashboardSession | None:
        return self.record

    async def get(self, _model: type[DashboardSession], _record_id: int) -> DashboardSession | None:
        return self.record

    async def delete(self, record: DashboardSession) -> None:
        self.deleted.append(record)
        self.record = None


class GitHubOAuthCallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.encryption_key = Fernet.generate_key().decode("ascii")
        self.records: list[DashboardSession] = []
        self.requests: list[httpx.Request] = []

    def settings(self) -> Settings:
        return Settings(
            github_oauth_client_id="client-id",
            github_oauth_client_secret="oauth-client-secret-for-test",
            github_app_slug="docdrift-test-app",
            dashboard_session_encryption_key=self.encryption_key,
            dashboard_oauth_redirect_uri="http://localhost:8000/auth/github/callback",
            dashboard_origin="http://localhost:5173",
            dashboard_cookie_secure=False,
        )

    def client(self, handler: Callable[[httpx.Request], httpx.Response]) -> TestClient:
        def http_client_factory(**kwargs: object) -> httpx.AsyncClient:
            def record_and_handle(request: httpx.Request) -> httpx.Response:
                self.requests.append(request)
                return handler(request)

            return httpx.AsyncClient(
                transport=httpx.MockTransport(record_and_handle), **kwargs
            )

        app = create_app(self.settings(), session_factory=lambda: _Session(self.records))  # type: ignore[arg-type]
        app.state.github_http_client_factory = http_client_factory
        return TestClient(app, follow_redirects=False)

    def callback(self, client: TestClient, *, code: str = "sensitive-authorization-code"):
        login = client.get("/auth/github/login")
        authorization = parse_qs(urlsplit(login.headers["location"]).query)
        self.assertNotIn("scope", authorization)
        state = authorization["state"][0]
        return client.get("/auth/github/callback", params={"code": code, "state": state}), state

    def test_successful_exchange_identity_and_session_creation(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/access_token"):
                return httpx.Response(200, json={"access_token": "sensitive-oauth-access-token"})
            return httpx.Response(200, json={"id": 123, "login": "maintainer"})

        with self.client(handler) as client:
            response, _ = self.callback(client)
            self.assertEqual(response.status_code, 303)
            self.assertEqual(len(self.requests), 2)
            self.assertEqual(self.records[0].github_user_id, 123)
            self.assertEqual(self.records[0].github_login, "maintainer")
            self.assertEqual(
                Fernet(self.encryption_key.encode()).decrypt(
                    self.records[0].encrypted_access_token.encode()
                ),
                b"sensitive-oauth-access-token",
            )
            self.assertIn("docdrift_session", response.headers["set-cookie"])
            session_response = client.get("/auth/session")
            self.assertEqual(session_response.status_code, 200)
            self.assertEqual(
                session_response.json()["github_app_install_url"],
                "https://github.com/apps/docdrift-test-app/installations/new",
            )

    def test_token_exchange_failure_logs_safe_stage_and_redacts_values(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "error": "incorrect_client_credentials",
                    "error_description": "oauth-client-secret-for-test sensitive-authorization-code",
                },
            )

        with (
            self.client(handler) as client,
            self.assertLogs("docdrift_api.dashboard", level="WARNING") as logs,
        ):
            response, state = self.callback(client)

        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["location"].endswith("?auth_error=failed"))
        self.assertIn("stage=token_exchange", logs.output[0])
        self.assertIn("reason=incorrect_client_credentials", logs.output[0])
        self.assertIn("upstream_status=200", logs.output[0])
        for sensitive in (
            "oauth-client-secret-for-test",
            "sensitive-authorization-code",
            "sensitive-oauth-access-token",
            state,
        ):
            self.assertNotIn(sensitive, "\n".join(logs.output))
        self.assertEqual(self.records, [])

    def test_token_exchange_transport_failure_returns_safe_recovery_redirect(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("sensitive transport detail")

        with (
            self.client(handler) as client,
            self.assertLogs("docdrift_api.dashboard", level="WARNING") as logs,
        ):
            response, _ = self.callback(client)

        self.assertEqual(response.status_code, 303)
        self.assertIn("stage=token_exchange", logs.output[0])
        self.assertIn("reason=request_failed", logs.output[0])
        self.assertNotIn("sensitive transport detail", logs.output[0])
        self.assertEqual(self.records, [])

    def test_identity_failure_is_distinguished_from_token_exchange(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/access_token"):
                return httpx.Response(200, json={"access_token": "sensitive-oauth-access-token"})
            return httpx.Response(401, json={"message": "sensitive-oauth-access-token rejected"})

        with (
            self.client(handler) as client,
            self.assertLogs("docdrift_api.dashboard", level="WARNING") as logs,
        ):
            response, state = self.callback(client)

        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["location"].endswith("?auth_error=failed"))
        self.assertIn("stage=github_identity", logs.output[0])
        self.assertIn("upstream_status=401", logs.output[0])
        self.assertNotIn("sensitive-oauth-access-token", logs.output[0])
        self.assertNotIn(state, logs.output[0])
        self.assertEqual(self.records, [])

    def test_callback_query_is_removed_from_uvicorn_access_log_scope(self) -> None:
        scope: dict[str, object] = {
            "path": "/auth/github/callback",
            "query_string": b"code=secret-code&state=secret-state",
        }
        _redact_oauth_callback_query(scope)
        self.assertEqual(scope["query_string"], b"")
        self.assertNotIn("secret-code", repr(scope))
        self.assertNotIn("secret-state", repr(scope))

    def test_state_failure_is_safe_and_does_not_contact_github(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            self.fail("GitHub must not be contacted when state validation fails")

        with (
            self.client(handler) as client,
            self.assertLogs("docdrift_api.dashboard", level="WARNING") as logs,
        ):
            login = client.get("/auth/github/login")
            state = parse_qs(urlsplit(login.headers["location"]).query)["state"][0]
            invalid_state = f"{state}tampered"
            response = client.get(
                "/auth/github/callback",
                params={"code": "sensitive-authorization-code", "state": invalid_state},
            )

        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["location"].endswith("?auth_error=failed"))
        self.assertIn("stage=state_validation", logs.output[0])
        self.assertNotIn("sensitive-authorization-code", logs.output[0])
        self.assertNotIn(state, logs.output[0])
        self.assertEqual(self.requests, [])

    def test_github_cancellation_returns_to_recoverable_welcome_state(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            self.fail("GitHub must not be contacted when authorization was cancelled")

        with (
            self.client(handler) as client,
            self.assertLogs("docdrift_api.dashboard", level="WARNING") as logs,
        ):
            login = client.get("/auth/github/login")
            state = parse_qs(urlsplit(login.headers["location"]).query)["state"][0]
            response = client.get("/auth/github/callback", params={"state": state, "error": "access_denied"})

        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["location"].endswith("?auth_error=cancelled"))
        self.assertIn("stage=authorization reason=authorization_cancelled", logs.output[0])
        self.assertNotIn(state, logs.output[0])
        self.assertEqual(self.requests, [])

    def test_non_callback_query_is_not_modified(self) -> None:
        scope: dict[str, object] = {
            "path": "/auth/session",
            "query_string": b"page=2",
        }
        _redact_oauth_callback_query(scope)
        self.assertEqual(scope["query_string"], b"page=2")

    def test_expired_server_session_can_be_safely_logged_out(self) -> None:
        csrf_token = "expired-session-csrf"
        record = DashboardSession(
            token_hash=_digest("expired-session-token"),
            github_user_id=123,
            github_login="maintainer",
            encrypted_access_token="unused",
            csrf_token_hash=_digest(csrf_token),
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        record.id = 17
        database = _LogoutSession(record)
        app = create_app(self.settings(), session_factory=lambda: database)  # type: ignore[arg-type]
        with TestClient(app) as client:
            client.cookies.set("docdrift_session", "expired-session-token")
            client.cookies.set("docdrift_csrf", csrf_token)
            response = client.post("/auth/logout", headers={"X-CSRF-Token": csrf_token})

        self.assertEqual(response.status_code, 204)
        self.assertEqual(database.deleted, [record])
        self.assertIn("docdrift_session", response.headers["set-cookie"])
        self.assertIn("Max-Age=0", response.headers["set-cookie"])

    def test_logout_still_rejects_invalid_csrf_for_expired_session(self) -> None:
        csrf_token = "expired-session-csrf"
        record = DashboardSession(
            token_hash=_digest("expired-session-token"),
            github_user_id=123,
            github_login="maintainer",
            encrypted_access_token="unused",
            csrf_token_hash=_digest(csrf_token),
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        record.id = 17
        database = _LogoutSession(record)
        app = create_app(self.settings(), session_factory=lambda: database)  # type: ignore[arg-type]
        with TestClient(app) as client:
            client.cookies.set("docdrift_session", "expired-session-token")
            client.cookies.set("docdrift_csrf", csrf_token)
            response = client.post("/auth/logout", headers={"X-CSRF-Token": "wrong-token"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(database.deleted, [])
