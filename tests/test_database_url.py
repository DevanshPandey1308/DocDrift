from __future__ import annotations

import os
import ssl
import unittest
from unittest.mock import patch

from docdrift_api.config import Settings
from docdrift_api.database import asyncpg_connect_args, normalize_async_database_url
from sqlalchemy.ext.asyncio import create_async_engine


class DatabaseUrlTests(unittest.TestCase):
    def test_verified_tls_uses_platform_trust_and_hostname_verification(self) -> None:
        with patch(
            "docdrift_api.database.ssl.create_default_context",
            return_value=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
        ) as create_context:
            connect_args = asyncpg_connect_args(
                "postgresql+asyncpg://user:password@db.example/docdrift?ssl=verify-full"
            )

        context = connect_args["ssl"]
        create_context.assert_called_once_with()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_verify_ca_keeps_certificate_validation_without_hostname_check(self) -> None:
        connect_args = asyncpg_connect_args(
            "postgresql+asyncpg://user:password@db.example/docdrift?ssl=verify-ca"
        )
        self.assertFalse(connect_args["ssl"].check_hostname)
        self.assertEqual(connect_args["ssl"].verify_mode, ssl.CERT_REQUIRED)

    def test_non_verification_modes_keep_asyncpg_default_ssl_argument(self) -> None:
        self.assertEqual(
            asyncpg_connect_args(
                "postgresql+asyncpg://user:password@db.example/docdrift?ssl=require"
            ),
            {},
        )

    def test_normalization_maps_tls_mode_to_asyncpg_ssl_option(self) -> None:
        url = normalize_async_database_url(
            "postgresql://user:password@db.example/docdrift?sslmode=verify-full&application_name=docdrift"
        )

        engine = create_async_engine(url)
        try:
            _, connect_args = engine.sync_engine.dialect.create_connect_args(engine.url)
            self.assertEqual(connect_args["ssl"], "verify-full")
            self.assertEqual(connect_args["application_name"], "docdrift")
            self.assertNotIn("sslrootcert", connect_args)
            self.assertNotIn("sslmode", connect_args)
            self.assertEqual(engine.url.drivername, "postgresql+asyncpg")
        finally:
            engine.sync_engine.dispose()

    def test_normalization_preserves_urls_without_tls_mode(self) -> None:
        url = normalize_async_database_url("postgres://user:password@localhost/docdrift")
        self.assertEqual(url, "postgresql+asyncpg://user:password@localhost/docdrift")

    def test_normalization_rejects_conflicting_tls_options(self) -> None:
        with self.assertRaisesRegex(ValueError, "both sslmode and ssl"):
            normalize_async_database_url(
                "postgresql://user:password@db.example/docdrift?sslmode=verify-full&ssl=require"
            )

    def test_production_environment_upgrades_generated_require_to_verify_full(self) -> None:
        env = {
            "DOCDRIFT_ENVIRONMENT": "production",
            "DOCDRIFT_DATABASE_URL": (
                "postgresql://user:password@db.example/docdrift"
                "?sslmode=require&application_name=docdrift"
            ),
        }
        with patch.dict(os.environ, env, clear=True):
            settings = Settings.from_env()

        assert settings.database_url is not None
        url = normalize_async_database_url(settings.database_url)
        engine = create_async_engine(url)
        try:
            _, connect_args = engine.sync_engine.dialect.create_connect_args(engine.url)
            self.assertEqual(connect_args["ssl"], "verify-full")
            self.assertEqual(connect_args["application_name"], "docdrift")
        finally:
            engine.sync_engine.dispose()

    def test_production_environment_repairs_appended_tls_query_suffix(self) -> None:
        env = {
            "DOCDRIFT_ENVIRONMENT": "production",
            "DOCDRIFT_DATABASE_URL": (
                "postgresql://user:password@db.example/docdrift"
                "?sslmode=require?sslmode=verify-full"
            ),
        }
        with patch.dict(os.environ, env, clear=True):
            settings = Settings.from_env()

        assert settings.database_url is not None
        url = normalize_async_database_url(settings.database_url)
        engine = create_async_engine(url)
        try:
            _, connect_args = engine.sync_engine.dialect.create_connect_args(engine.url)
            self.assertEqual(connect_args["ssl"], "verify-full")
            self.assertEqual(
                settings.database_url,
                "postgresql://user:password@db.example/docdrift?sslmode=verify-full",
            )
        finally:
            engine.sync_engine.dispose()

    def test_production_environment_preserves_existing_verified_modes(self) -> None:
        for mode in ("verify-ca", "verify-full"):
            with self.subTest(mode=mode), patch.dict(
                os.environ,
                {
                    "DOCDRIFT_ENVIRONMENT": "production",
                    "DOCDRIFT_DATABASE_URL": (
                        f"postgresql://user:password@db.example/docdrift?sslmode={mode}"
                    ),
                },
                clear=True,
            ):
                settings = Settings.from_env()
                self.assertIn(f"sslmode={mode}", settings.database_url or "")

    def test_production_environment_does_not_rewrite_malformed_or_private_urls(self) -> None:
        malformed = "postgresql://user:password@db.example/docdrift?sslmode=unknown"
        private = "postgresql://user:password@localhost/docdrift?sslmode=require"
        for value in (malformed, private):
            with self.subTest(value="malformed" if value == malformed else "private"), patch.dict(
                os.environ,
                {"DOCDRIFT_ENVIRONMENT": "production", "DOCDRIFT_DATABASE_URL": value},
                clear=True,
            ):
                settings = Settings.from_env()
                self.assertEqual(settings.database_url, value)
