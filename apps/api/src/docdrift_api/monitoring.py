"""Persistence helpers for explicit, user-scoped repository monitoring."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .models import Installation, Repository, RepositoryConnection


async def replace_user_repository_connections(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    github_user_id: int,
    repository_ids: Collection[int],
    available_repository_ids: Collection[int],
) -> int:
    """Replace a user's selection after intersecting it with live authorized IDs."""
    chosen = set(repository_ids)
    if not chosen.issubset(set(available_repository_ids)):
        raise ValueError("A selected repository is not currently authorized.")

    async with session_factory() as session, session.begin():
        # Serialize full-selection replacements for one account. The unique constraint
        # remains the final duplicate-request guard for parallel HTTP deliveries.
        await session.execute(select(func.pg_advisory_xact_lock(github_user_id)))
        rows = await session.scalars(
            select(Repository.id).where(
                Repository.id.in_(chosen) if chosen else Repository.id == -1,
                Repository.github_repository_id.is_not(None),
                Repository.installation_id.is_not(None),
            )
        )
        if set(rows) != chosen:
            raise ValueError("A selected repository is no longer available.")

        removal = delete(RepositoryConnection).where(
            RepositoryConnection.github_user_id == github_user_id
        )
        if chosen:
            removal = removal.where(RepositoryConnection.repository_id.not_in(chosen))
        await session.execute(removal)
        if chosen:
            await session.execute(
                insert(RepositoryConnection)
                .values(
                    [
                        {"github_user_id": github_user_id, "repository_id": repository_id}
                        for repository_id in chosen
                    ]
                )
                .on_conflict_do_nothing(
                    constraint="uq_repository_connection_user_repo"
                )
            )
    return len(chosen)


async def user_has_repository_connection(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    github_user_id: int,
    repository_id: int,
) -> bool:
    async with session_factory() as session:
        return bool(
            await session.scalar(
                select(
                    exists().where(
                        RepositoryConnection.github_user_id == github_user_id,
                        RepositoryConnection.repository_id == repository_id,
                    )
                )
            )
        )


async def repository_is_monitored(
    session_factory: async_sessionmaker[AsyncSession], *, repository_id: int
) -> bool:
    """Require both an active App installation association and at least one user choice."""
    statement = select(
        exists(
            select(Repository.id)
            .select_from(Repository)
            .join(Installation, Repository.installation_id == Installation.id)
            .join(RepositoryConnection, RepositoryConnection.repository_id == Repository.id)
            .where(
                Repository.id == repository_id,
                Repository.github_repository_id.is_not(None),
            )
        )
    )
    async with session_factory() as session:
        return bool(await session.scalar(statement))


async def github_repository_is_monitored(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    github_repository_id: int,
    github_installation_id: int,
) -> bool:
    statement = select(
        exists(
            select(Repository.id)
            .select_from(Repository)
            .join(Installation, Repository.installation_id == Installation.id)
            .join(RepositoryConnection, RepositoryConnection.repository_id == Repository.id)
            .where(
                Repository.github_repository_id == github_repository_id,
                Installation.github_installation_id == github_installation_id,
            )
        )
    )
    async with session_factory() as session:
        return bool(await session.scalar(statement))


async def detach_installation_repositories(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    github_installation_id: int,
    github_repository_ids: Collection[int] | None = None,
) -> int:
    """Detach revoked App access while leaving repositories and their history intact."""
    async with session_factory() as session, session.begin():
        installation_id = await session.scalar(
            select(Installation.id).where(
                Installation.github_installation_id == github_installation_id
            )
        )
        if installation_id is None:
            return 0
        statement = select(Repository.id).where(Repository.installation_id == installation_id)
        if github_repository_ids is not None:
            ids = set(github_repository_ids)
            if not ids:
                return 0
            statement = statement.where(Repository.github_repository_id.in_(ids))
        repository_ids = list(await session.scalars(statement))
        if not repository_ids:
            return 0
        await session.execute(
            update(Repository)
            .where(Repository.id.in_(repository_ids))
            .values(installation_id=None)
        )
        return len(repository_ids)
