from __future__ import annotations

import unittest

from docdrift_api.database import normalize_async_database_url
from sqlalchemy.ext.asyncio import create_async_engine


class DatabaseUrlTests(unittest.TestCase):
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
