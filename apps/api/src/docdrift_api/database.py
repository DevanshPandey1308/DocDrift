"""Async PostgreSQL engine and session factory helpers."""

from __future__ import annotations

import ssl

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
    url = url.set(query=query)
    return url.render_as_string(hide_password=False)


def asyncpg_connect_args(database_url: str) -> dict[str, ssl.SSLContext]:
    """Build an explicit system-trust SSL context for verified asyncpg TLS."""
    url = make_url(database_url)
    mode = url.query.get("ssl", url.query.get("sslmode"))
    if isinstance(mode, tuple):
        if len(mode) != 1:
            raise ValueError("DOCDRIFT_DATABASE_URL must specify at most one TLS mode.")
        mode = mode[0]
    if mode not in {"verify-ca", "verify-full"}:
        return {}

    # asyncpg's string modes look for ~/.postgresql/root.crt. An SSLContext
    # created from the platform trust store avoids that per-user-file default.
    context = ssl.create_default_context()
    context.check_hostname = mode == "verify-full"
    context.verify_mode = ssl.CERT_REQUIRED
    return {"ssl": context}


def create_session_factory(
    database_url: str,
) -> tuple[async_sessionmaker[AsyncSession], AsyncEngine]:
    """Create one reusable async engine and its session factory."""
    normalized_url = normalize_async_database_url(database_url)
    engine = create_async_engine(
        normalized_url,
        connect_args=asyncpg_connect_args(normalized_url),
        pool_pre_ping=True,
    )
    return async_sessionmaker(engine, expire_on_commit=False), engine


async def dispose_engine(engine: AsyncEngine) -> None:
    """Dispose an engine created by ``create_session_factory``."""
    await engine.dispose()
