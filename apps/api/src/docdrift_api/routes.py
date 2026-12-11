"""HTTP route definitions for the API adapter."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Literal, cast

from arq.connections import ArqRedis
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .config import Settings

SERVICE_NAME = "docdrift-api"
logger = logging.getLogger(__name__)


def _database_error_diagnostics(error: Exception) -> dict[str, str]:
    """Return allowlisted readiness diagnostics without exception text or URLs."""
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in chain:
        chain.append(current)
        current = current.__cause__ or current.__context__

    error_types = [type(item).__name__ for item in chain]
    sqlstate = next(
        (
            state
            for item in chain
            if isinstance((state := getattr(item, "sqlstate", None)), str)
            and re.fullmatch(r"[0-9A-Z]{5}", state)
        ),
        None,
    )
    descriptions = " ".join(str(item).lower() for item in chain)
    if any("ssl" in name.lower() or "certificate" in name.lower() for name in error_types) or any(
        hint in descriptions for hint in ("certificate verify", "hostname mismatch", "ssl error")
    ):
        category = "tls_verification"
    elif any(isinstance(item, FileNotFoundError) for item in chain):
        category = "missing_file_dependency"
    elif (sqlstate or "").startswith("28") or "authentication failed" in descriptions:
        category = "authentication"
    elif any("timeout" in name.lower() for name in error_types) or "timed out" in descriptions:
        category = "timeout"
    elif any("gaierror" in name.lower() for name in error_types) or "name or service not known" in descriptions:
        category = "name_resolution"
    elif "refused" in descriptions:
        category = "connection_refused"
    else:
        category = "connection_or_query_failure"

    diagnostics = {
        "category": category,
        "error_type": error_types[0],
        "cause_type": error_types[-1],
    }
    missing_file = next((item for item in chain if isinstance(item, FileNotFoundError)), None)
    if missing_file is not None:
        filename = getattr(missing_file, "filename", None)
        basename = Path(filename).name.lower() if isinstance(filename, str) else ""
        if basename in {"ca-certificates.crt", "ca-bundle.crt", "cert.pem", "ca.pem"}:
            diagnostics["file_role"] = "system_trust_store"
        elif Path(basename).suffix in {".pem", ".crt", ".cer"}:
            diagnostics["file_role"] = "configured_tls_file"
        else:
            diagnostics["file_role"] = "unspecified_file"
    if sqlstate is not None:
        diagnostics["sqlstate"] = sqlstate
    return diagnostics


class HealthResponse(BaseModel):
    status: Literal["healthy"]
    service: str
    version: str


class ReadinessResponse(BaseModel):
    """Dependency readiness suitable for a load balancer or container probe."""

    status: Literal["ready", "not_ready"]
    service: str
    version: str
    database: Literal["ok", "unavailable"]
    queue: Literal["ok", "unavailable"]


async def _database_probe(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session:
        await session.execute(text("SELECT 1"))


async def _queue_probe(pool: ArqRedis) -> None:
    await pool.ping()


def create_health_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse(status="healthy", service=SERVICE_NAME, version=settings.version)

    @router.get(
        "/ready",
        response_model=ReadinessResponse,
        responses={503: {"model": ReadinessResponse}},
        tags=["health"],
        include_in_schema=False,
    )
    async def readiness(request: Request) -> ReadinessResponse | JSONResponse:
        """Report readiness only when PostgreSQL and Redis respond promptly."""
        factory = getattr(request.app.state, "session_factory", None)
        pool = getattr(request.app.state, "redis_pool", None)
        database_ok = False
        queue_ok = False
        try:
            if factory is not None:
                await asyncio.wait_for(
                    _database_probe(cast(async_sessionmaker[AsyncSession], factory)),
                    timeout=2,
                )
                database_ok = True
        except (SQLAlchemyError, TimeoutError, OSError, RuntimeError) as error:
            database_ok = False
            diagnostics = _database_error_diagnostics(error)
            logger.warning(
                "database_readiness_failed category=%s error_type=%s cause_type=%s sqlstate=%s file_role=%s",
                diagnostics["category"],
                diagnostics["error_type"],
                diagnostics["cause_type"],
                diagnostics.get("sqlstate", "none"),
                diagnostics.get("file_role", "none"),
            )
        try:
            if pool is not None:
                await asyncio.wait_for(_queue_probe(cast(ArqRedis, pool)), timeout=2)
                queue_ok = True
        except (RedisError, TimeoutError, OSError, RuntimeError):
            queue_ok = False

        result = ReadinessResponse(
            status="ready" if database_ok and queue_ok else "not_ready",
            service=SERVICE_NAME,
            version=settings.version,
            database="ok" if database_ok else "unavailable",
            queue="ok" if queue_ok else "unavailable",
        )
        if not database_ok or not queue_ok:
            return JSONResponse(status_code=503, content=result.model_dump())
        return result

    return router
