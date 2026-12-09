"""FastAPI application setup."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from arq.connections import ArqRedis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.ext.asyncio.engine import AsyncEngine

from .config import Settings
from .dashboard import create_dashboard_router
from .database import create_session_factory, dispose_engine
from .queue import close_queue_pool, create_queue_pool
from .routes import create_health_router
from .webhooks import create_webhook_router


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    redis_pool: ArqRedis | None = None,
) -> FastAPI:
    """Create an API app using explicit or environment-backed settings."""
    app_settings = settings or Settings.from_env()
    if app_settings.environment == "production":
        app_settings.validate_production_configuration(service="api")

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine: AsyncEngine | None = None
        owned_redis_pool: ArqRedis | None = None
        application.state.session_factory = session_factory
        application.state.redis_pool = redis_pool
        try:
            if session_factory is None and app_settings.database_url:
                application.state.session_factory, engine = create_session_factory(
                    app_settings.database_url
                )
            if redis_pool is None and app_settings.redis_url:
                owned_redis_pool = await create_queue_pool(app_settings.redis_url)
                application.state.redis_pool = owned_redis_pool
            yield
        finally:
            if owned_redis_pool is not None:
                await close_queue_pool(owned_redis_pool)
            if engine is not None:
                await dispose_engine(engine)

    application = FastAPI(title=app_settings.title, version=app_settings.version, lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[app_settings.dashboard_origin.rstrip("/")],
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    application.state.settings = app_settings
    application.state.github_http_client_factory = httpx.AsyncClient
    application.state.session_factory = session_factory
    application.state.redis_pool = redis_pool
    application.include_router(create_health_router(app_settings))
    application.include_router(create_webhook_router(app_settings))
    application.include_router(create_dashboard_router(app_settings))
    return application


app = create_app()
