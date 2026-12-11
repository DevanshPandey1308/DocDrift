from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from docdrift_api.config import Settings
from docdrift_api.database import normalize_async_database_url
from sqlalchemy.ext.asyncio import create_async_engine


class DatabaseUrlTests(unittest.TestCase):
    def test_verified_tls_uses_existing_system_ca_bundle_for_asyncpg(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            ca_bundle = Path(directory) / "system-ca-bundle.crt"
            ca_bundle.write_text("test bundle placeholder", encoding="ascii")
            with patch(
                "docdrift_api.database.ssl.get_default_verify_paths",
                return_value=SimpleNamespace(cafile=str(ca_bundle)),
            ):
                url = normalize_async_database_url(
                    "postgresql://user:password@db.example/docdrift?sslmode=verify-full"
                )

        engine = create_async_engine(url)
        try:
            self.assertEqual(engine.url.query["ssl"], "verify-full")
            self.assertIn("sslrootcert", engine.url.query)
            self.assertEqual(engine.url.query["sslrootcert"], str(ca_bundle))
            _, connect_args = engine.sync_engine.dialect.create_connect_args(engine.url)
            self.assertEqual(connect_args["ssl"], "verify-full")
            self.assertEqual(connect_args["sslrootcert"], str(ca_bundle))
        finally:
            engine.sync_engine.dispose()

    def test_normalization_maps_tls_mode_to_asyncpg_ssl_option(self) -> None:
        url = normalize_async_database_url(
            "postgresql://user:password@db.example/docdrift?sslmode=verify-full&application_name=docdrift"
        )

        engine = create_async_engine(url)
        try:
            _, connect_args = engine.sync_engine.dialect.create_connect_args(engine.url)
            self.assertEqual(connect_args["ssl"], "verify-full")
            self.assertEqual(connect_args["application_name"], "docdrift")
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
