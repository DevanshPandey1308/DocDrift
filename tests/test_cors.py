from __future__ import annotations

import unittest

from docdrift_api.config import Settings
from docdrift_api.main import create_app
from fastapi.testclient import TestClient


class DashboardCorsTests(unittest.TestCase):
    dashboard_origin = "https://dashboard.example.test"

    def setUp(self) -> None:
        self.client = TestClient(
            create_app(Settings(dashboard_origin=self.dashboard_origin))
        )

    def _preflight(
        self,
        *,
        path: str,
        origin: str = dashboard_origin,
        method: str,
        requested_headers: str = "content-type,x-csrf-token",
    ):
        return self.client.options(
            path,
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": requested_headers,
            },
        )

    def test_connection_write_and_disconnect_preflights_are_allowed(self) -> None:
        requests = (
            ("/repositories/connections", "PUT"),
            ("/repositories/42/connection", "DELETE"),
        )
        for path, method in requests:
            with self.subTest(path=path, method=method):
                response = self._preflight(path=path, method=method)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.headers["access-control-allow-origin"],
                    self.dashboard_origin,
                )
                self.assertEqual(response.headers["access-control-allow-credentials"], "true")
                self.assertIn(method, response.headers["access-control-allow-methods"])
                allowed_headers = response.headers["access-control-allow-headers"].lower()
                self.assertIn("content-type", allowed_headers)
                self.assertIn("x-csrf-token", allowed_headers)

    def test_legacy_post_sync_preflight_remains_allowed(self) -> None:
        response = self._preflight(path="/repositories/sync", method="POST")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["access-control-allow-origin"], self.dashboard_origin
        )

    def test_untrusted_origin_is_rejected(self) -> None:
        response = self._preflight(
            path="/repositories/connections",
            origin="https://attacker.example.test",
            method="PUT",
        )

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_unlisted_method_is_rejected(self) -> None:
        response = self._preflight(path="/repositories/connections", method="PATCH")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.headers["access-control-allow-origin"], self.dashboard_origin
        )

    def test_unlisted_request_header_is_rejected(self) -> None:
        response = self._preflight(
            path="/repositories/connections",
            method="PUT",
            requested_headers="content-type,x-csrf-token,authorization",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.headers["access-control-allow-origin"], self.dashboard_origin
        )


if __name__ == "__main__":
    unittest.main()
