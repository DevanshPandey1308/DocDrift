from __future__ import annotations

import asyncio
import os
import unittest
import uuid
from typing import Self

from docdrift_api.database import normalize_async_database_url
from docdrift_api.models import Base, Installation, Repository
from docdrift_api.monitoring import (
    detach_installation_repositories,
    github_repository_is_monitored,
    replace_user_repository_connections,
    repository_is_monitored,
    user_has_repository_connection,
)
from sqlalchemy import func, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DATABASE_URL = os.getenv("DOCDRIFT_TEST_DATABASE_URL")


class _StatementCaptureSession:
    statement: object | None = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def scalar(self, statement: object) -> bool:
        self.statement = statement
        return True


class _StatementCaptureFactory:
    def __init__(self) -> None:
        self.session = _StatementCaptureSession()

    def __call__(self) -> _StatementCaptureSession:
        return self.session


class MonitoringQueryCompilationTests(unittest.IsolatedAsyncioTestCase):
    async def test_existence_queries_compile_with_postgresql_select_projection(self) -> None:
        calls = (
            (repository_is_monitored, {"repository_id": 5}),
            (
                github_repository_is_monitored,
                {"github_repository_id": 50, "github_installation_id": 7},
            ),
        )
        for function, kwargs in calls:
            with self.subTest(function=function.__name__):
                factory = _StatementCaptureFactory()
                self.assertTrue(await function(factory, **kwargs))  # type: ignore[arg-type]
                assert factory.session.statement is not None
                sql = str(
                    factory.session.statement.compile(dialect=postgresql.dialect())  # type: ignore[attr-defined]
                )
                self.assertNotIn("SELECT *", sql.upper())
                self.assertIn("FROM repositories", sql)


@unittest.skipUnless(DATABASE_URL, "DOCDRIFT_TEST_DATABASE_URL is not configured")
class RepositoryMonitoringPostgreSQLTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        assert DATABASE_URL is not None
        self.schema = f"docdrift_monitoring_test_{uuid.uuid4().hex}"
        url = normalize_async_database_url(DATABASE_URL)
        self.admin_engine = create_async_engine(url)
        async with self.admin_engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.engine = create_async_engine(
            url,
            connect_args={"server_settings": {"search_path": self.schema}},
        )
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.installation_github_id = int(uuid.uuid4().hex[:12], 16)
        async with self.sessions() as session, session.begin():
            installation = Installation(github_installation_id=self.installation_github_id)
            repository = Repository(
                installation=installation,
                github_repository_id=int(uuid.uuid4().hex[:12], 16),
                full_name=f"monitoring-tests/{uuid.uuid4().hex}",
                is_private=True,
            )
            session.add(repository)
            await session.flush()
            self.repository_id = repository.id
            self.github_repository_id = repository.github_repository_id

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()
        async with self.admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        await self.admin_engine.dispose()

    async def test_selection_is_idempotent_user_scoped_and_preserves_repository(self) -> None:
        for user_id in (41001, 41002):
            self.assertEqual(
                await replace_user_repository_connections(
                    self.sessions,
                    github_user_id=user_id,
                    repository_ids=[self.repository_id],
                    available_repository_ids=[self.repository_id],
                ),
                1,
            )
        await asyncio.gather(*(
            replace_user_repository_connections(
                self.sessions,
                github_user_id=41001,
                repository_ids=[self.repository_id],
                available_repository_ids=[self.repository_id],
            )
            for _ in range(3)
        ))
        async with self.sessions() as session:
            connection_count = await session.scalar(
                select(func.count()).select_from(Base.metadata.tables["repository_connections"])
            )
            repository_exists = await session.get(Repository, self.repository_id)
        self.assertEqual(connection_count, 2)
        self.assertIsNotNone(repository_exists)
        self.assertTrue(await user_has_repository_connection(
            self.sessions, github_user_id=41001, repository_id=self.repository_id
        ))

        await replace_user_repository_connections(
            self.sessions,
            github_user_id=41001,
            repository_ids=[],
            available_repository_ids=[],
        )
        self.assertFalse(await user_has_repository_connection(
            self.sessions, github_user_id=41001, repository_id=self.repository_id
        ))
        self.assertTrue(await user_has_repository_connection(
            self.sessions, github_user_id=41002, repository_id=self.repository_id
        ))
        self.assertTrue(await repository_is_monitored(
            self.sessions, repository_id=self.repository_id
        ))

    async def test_webhook_monitoring_requires_selected_repo_and_current_installation(self) -> None:
        self.assertFalse(await github_repository_is_monitored(
            self.sessions,
            github_repository_id=self.github_repository_id,
            github_installation_id=self.installation_github_id,
        ))
        await replace_user_repository_connections(
            self.sessions,
            github_user_id=41001,
            repository_ids=[self.repository_id],
            available_repository_ids=[self.repository_id],
        )
        self.assertTrue(await github_repository_is_monitored(
            self.sessions,
            github_repository_id=self.github_repository_id,
            github_installation_id=self.installation_github_id,
        ))
        self.assertFalse(await github_repository_is_monitored(
            self.sessions,
            github_repository_id=self.github_repository_id,
            github_installation_id=self.installation_github_id + 1,
        ))
        await detach_installation_repositories(
            self.sessions, github_installation_id=self.installation_github_id
        )
        self.assertFalse(await repository_is_monitored(
            self.sessions, repository_id=self.repository_id
        ))
        async with self.sessions() as session:
            self.assertIsNotNone(await session.get(Repository, self.repository_id))
