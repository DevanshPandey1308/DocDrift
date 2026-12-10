from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from docdrift_api.config import Settings
from docdrift_api.github_installations import (
    GitHubInstallationClient,
    GitHubInstallationSyncError,
)


class GitHubAppPrivateKeyConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        cls._pem = cls._private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")

    def _settings_with_key(self, value: str) -> Settings:
        with patch.dict(
            "os.environ",
            {
                "DOCDRIFT_GITHUB_APP_ID": "123",
                "DOCDRIFT_GITHUB_APP_PRIVATE_KEY": value,
            },
            clear=True,
        ):
            return Settings.from_env()

    def _assert_parses_as_rsa(self, value: str | None) -> None:
        if value is None:
            self.fail("Expected a normalized private key.")
        parsed = serialization.load_pem_private_key(value.encode("utf-8"), password=None)
        self.assertIsInstance(parsed, rsa.RSAPrivateKey)
        self.assertEqual(
            parsed.public_key().public_numbers(),
            self._private_key.public_key().public_numbers(),
        )

    def test_normalizes_supported_inline_key_representations(self) -> None:
        variants = (
            self._pem,
            self._pem.replace("\n", r"\n"),
            f'"{self._pem}"',
            self._pem.replace("\n", "\r\n"),
            " ".join(self._pem.splitlines()),
        )
        for variant in variants:
            with self.subTest(representation="PEM form"):
                settings = self._settings_with_key(variant)
                self._assert_parses_as_rsa(settings.github_app_private_key)
                self.assertFalse(self._pem in repr(settings))

    def test_normalizes_single_line_rsa_private_key_header(self) -> None:
        traditional_pem = self._private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        settings = self._settings_with_key(" ".join(traditional_pem.splitlines()))
        self._assert_parses_as_rsa(settings.github_app_private_key)

    def test_private_key_path_takes_precedence_and_loads_at_settings_creation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            key_path = Path(temporary_directory) / "github-app.pem"
            key_path.write_text(self._pem, encoding="utf-8")
            with patch.dict(
                "os.environ",
                {
                    "DOCDRIFT_GITHUB_APP_ID": "123",
                    "DOCDRIFT_GITHUB_APP_PRIVATE_KEY": "invalid inline value",
                    "DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH": str(key_path),
                },
                clear=True,
            ):
                settings = Settings.from_env()
        self._assert_parses_as_rsa(settings.github_app_private_key)
        self.assertFalse(self._pem in repr(settings))

    def test_unreadable_key_path_has_secret_free_configuration_error(self) -> None:
        with patch.dict(
            "os.environ",
            {"DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH": "missing-private-key-file.pem"},
            clear=True,
        ), self.assertRaisesRegex(
            ValueError,
            "DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH could not be read as UTF-8",
        ) as raised:
            Settings.from_env()
        self.assertFalse(self._pem in str(raised.exception))

    def test_garbage_key_has_safe_format_diagnostic_and_no_key_text(self) -> None:
        private_text = "private-key-content-must-not-appear"
        client = GitHubInstallationClient("123", private_text)
        with self.assertRaises(GitHubInstallationSyncError) as raised:
            client._app_jwt()

        error = raised.exception
        self.assertEqual(error.diagnostic_code, "invalid_private_key_format")
        self.assertEqual(
            error.upstream_detail,
            "pem_lines=1;pem_header_present=false;pem_footer_present=false",
        )
        self.assertFalse(private_text in str(error))
        self.assertFalse(private_text in (error.upstream_detail or ""))

    def test_production_settings_require_https_secure_cookies_and_required_secrets(self) -> None:
        valid_settings = {
            "environment": "production",
            "github_webhook_secret": "w" * 40,
            "github_app_id": "123",
            "github_app_slug": "docdrift-app",
            "github_app_private_key": self._pem,
            "database_url": "postgresql+asyncpg://user:pass@db.example/docdrift?sslmode=verify-full",
            "redis_url": "rediss://user:pass@redis.example:6380/0",
            "github_oauth_client_id": "client-id",
            "github_oauth_client_secret": "oauth-secret",
            "dashboard_session_encryption_key": Fernet.generate_key().decode("ascii"),
            "dashboard_oauth_redirect_uri": "https://dashboard.example/api/auth/github/callback",
            "dashboard_origin": "https://dashboard.example",
            "dashboard_cookie_secure": True,
        }
        settings = Settings(**valid_settings)
        settings.validate_production_configuration(service="api")
        self.assertEqual(settings.environment, "production")
        Settings(**{**valid_settings, "redis_url": "valkeys://user:pass@redis.example:6380/0"}).validate_production_configuration(service="api")

        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            Settings(**{**valid_settings, "dashboard_origin": "http://dashboard.example"}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "must be true"):
            Settings(**{**valid_settings, "dashboard_cookie_secure": False}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "at least 32 characters"):
            Settings(**{**valid_settings, "github_webhook_secret": "short"}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "valid Fernet key"):
            Settings(**{**valid_settings, "dashboard_session_encryption_key": "bad-key"}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "valid unencrypted PEM"):
            Settings(**{**valid_settings, "github_app_private_key": "not-a-key"}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "must use rediss"):
            Settings(**{**valid_settings, "redis_url": "redis://user:pass@external.example:6379/0"}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "must verify PostgreSQL TLS"):
            Settings(**{**valid_settings, "database_url": "postgresql+asyncpg://user:pass@db.example/docdrift"}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "must verify PostgreSQL TLS"):
            Settings(**{**valid_settings, "database_url": "postgresql+asyncpg://user:pass@db.example/docdrift?sslmode=require"}).validate_production_configuration(service="api")
        with self.assertRaisesRegex(ValueError, "dashboard origin"):
            Settings(**{**valid_settings, "dashboard_oauth_redirect_uri": "https://api.example/auth/github/callback"}).validate_production_configuration(service="api")

    def test_production_configuration_error_names_missing_setting_without_values(self) -> None:
        secret_marker = "DO_NOT_PRINT_THIS_WEBHOOK_VALUE"
        with self.assertRaises(ValueError) as raised:
            Settings(environment="production", github_webhook_secret=secret_marker).validate_production_configuration(service="api")

        message = str(raised.exception)
        self.assertIn("DOCDRIFT_DATABASE_URL", message)
        self.assertNotIn(secret_marker, message)

    def test_github_app_slug_is_validated_and_worker_does_not_require_it(self) -> None:
        with self.assertRaisesRegex(ValueError, "valid GitHub App slug"):
            Settings(github_app_slug="https://github.com/apps/not-a-slug")
        settings = Settings(
            environment="production",
            github_app_id="123",
            github_app_private_key=self._pem,
            database_url="postgresql+asyncpg://user:pass@db.example/docdrift?sslmode=verify-full",
            redis_url="rediss://user:pass@redis.example:6380/0",
        )
        settings.validate_production_configuration(service="worker")
        with self.assertRaisesRegex(ValueError, "DOCDRIFT_GITHUB_APP_SLUG"):
            settings.validate_production_configuration(service="api")

    def test_worker_production_validation_does_not_require_dashboard_secrets(self) -> None:
        settings = Settings(
            environment="production",
            github_app_id="123",
            github_app_private_key=self._pem,
            database_url="postgresql+asyncpg://user:pass@db.example/docdrift?sslmode=verify-full",
            redis_url="rediss://user:pass@redis.example:6380/0",
        )
        settings.validate_production_configuration(service="worker")


if __name__ == "__main__":
    unittest.main()
