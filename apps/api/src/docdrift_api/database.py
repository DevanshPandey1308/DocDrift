"""Async PostgreSQL engine and session factory helpers."""

from __future__ import annotations

import ssl
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.asyncio.engine import AsyncEngine


def normalize_async_database_url(database_url: str) -> str:
    """Select asyncpg and translate libpq TLS mode to asyncpg's ``ssl`` option."""
    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+asyncpg")
    elif url.drivername != "postgresql+asyncpg":
        raise ValueError("DOCDRIFT_DATABASE_URL must be a PostgreSQL URL using asyncpg.")

    query = dict(url.query)
    sslmode = query.pop("sslmode", None)
    if sslmode is not None:
        if "ssl" in query:
            raise ValueError("DOCDRIFT_DATABASE_URL cannot contain both sslmode and ssl options.")
        if isinstance(sslmode, tuple):
            if len(sslmode) != 1:
                raise ValueError("DOCDRIFT_DATABASE_URL must specify at most one sslmode.")
            sslmode = sslmode[0]
        query["ssl"] = sslmode
        if sslmode in {"verify-ca", "verify-full"} and "sslrootcert" not in query:
            ca_bundle = ssl.get_default_verify_paths().cafile
            if ca_bundle and Path(ca_bundle).is_file():
                # asyncpg's libpq-compatible verify modes default to
                # ~/.postgresql/root.crt instead of the system trust store.
                # Point it at Python/OpenSSL's system bundle explicitly.
                query["sslrootcert"] = ca_bundle
    url = url.set(query=query)
    return url.render_as_string(hide_password=False)


def create_session_factory(
    database_url: str,
) -> tuple[async_sessionmaker[AsyncSession], AsyncEngine]:
    """Create one reusable async engine and its session factory."""
    engine = create_async_engine(normalize_async_database_url(database_url), pool_pre_ping=True)
    return async_sessionmaker(engine, expire_on_commit=False), engine


async def dispose_engine(engine: AsyncEngine) -> None:
    """Dispose an engine created by ``create_session_factory``."""
    await engine.dispose()
