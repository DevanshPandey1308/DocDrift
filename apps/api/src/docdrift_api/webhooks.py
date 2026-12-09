"""GitHub webhook signature and request validation."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from typing import Any, Literal, NoReturn

from arq.connections import ArqRedis
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .config import Settings
from .monitoring import detach_installation_repositories, github_repository_is_monitored
from .persistence import PersistenceResult, PullRequestRecord, persist_pull_request
from .queue import enqueue_run

logger = logging.getLogger(__name__)

MAX_DELIVERY_ID_LENGTH = 255
MAX_WEBHOOK_BODY_BYTES = 25_000_000
_SIGNATURE_HEX = re.compile(r"^[0-9a-fA-F]{64}$")


def _reject_nonstandard_json_constant(value: str) -> NoReturn:
    raise ValueError(f"Invalid JSON constant: {value}")


class WebhookResponse(BaseModel):
    status: Literal["accepted", "duplicate", "ignored"]
    event: str
    delivery_id: str
    message: str


class WebhookError(BaseModel):
    code: str
    message: str


class WebhookErrorResponse(BaseModel):
    error: WebhookError


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    body = WebhookErrorResponse(error=WebhookError(code=code, message=message))
    return JSONResponse(status_code=status_code, content=body.model_dump())


def _signature_is_valid(header: str, secret: str, body: bytes) -> bool:
    prefix = "sha256="
    if not header.startswith(prefix):
        return False
    provided_hex = header[len(prefix) :]
    if not _SIGNATURE_HEX.fullmatch(provided_hex):
        return False

    expected_digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    provided_digest = bytes.fromhex(provided_hex)
    return hmac.compare_digest(expected_digest, provided_digest)


async def _read_bounded_body(request: Request) -> bytes | None:
    """Read a request body only up to the GitHub webhook payload limit."""
    content_length = request.headers.get("content-length")
    if content_length is not None:
        if not content_length.isascii() or not content_length.isdecimal():
            raise ValueError("Invalid Content-Length header.")
        if int(content_length) > MAX_WEBHOOK_BODY_BYTES:
            return None

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_WEBHOOK_BODY_BYTES:
            return None
        body.extend(chunk)
    return bytes(body)


class PayloadValidationError(ValueError):
    """A signed pull-request event lacks fields needed for durable intake."""


def _positive_integer(value: Any, field: str, *, optional: bool = False) -> int | None:
    if optional and value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise PayloadValidationError(f"{field} must be a positive integer.")
    return int(value)


def _required_object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PayloadValidationError(f"{field} must be an object.")
    return value


def _required_text(value: Any, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip() or len(value) > maximum:
        raise PayloadValidationError(f"{field} must contain 1 to {maximum} valid characters.")
    return value


def _pull_request_record(payload: dict[str, Any]) -> PullRequestRecord:
    repository = _required_object(payload.get("repository"), "repository")
    pull_request = _required_object(payload.get("pull_request"), "pull_request")
    head = _required_object(pull_request.get("head"), "pull_request.head")
    repository_name = _required_text(repository.get("full_name"), "repository.full_name", 255)
    repository_id = _positive_integer(
        repository.get("id"), "repository.id", optional=True
    )
    is_private = repository.get("private")
    if is_private is not None and not isinstance(is_private, bool):
        raise PayloadValidationError("repository.private must be a boolean.")
    pull_request_number = _positive_integer(pull_request.get("number"), "pull_request.number")
    head_sha = _required_text(head.get("sha"), "pull_request.head.sha", 128)
    base_sha: str | None = None
    base_value = pull_request.get("base")
    if base_value is not None:
        base = _required_object(base_value, "pull_request.base")
        base_sha = _required_text(base.get("sha"), "pull_request.base.sha", 128)
        if not re.fullmatch(r"[0-9a-fA-F]{40}", base_sha):
            raise PayloadValidationError("pull_request.base.sha must be a 40-character commit SHA.")

    installation_id: int | None = None
    installation_value = payload.get("installation")
    if installation_value is not None:
        installation = _required_object(installation_value, "installation")
        installation_id = _positive_integer(
            installation.get("id"), "installation.id", optional=True
        )

    assert pull_request_number is not None
    return PullRequestRecord(
        repository_full_name=repository_name,
        github_repository_id=repository_id,
        installation_id=installation_id,
        pull_request_number=pull_request_number,
        head_sha=head_sha,
        base_sha=base_sha,
        is_private=is_private,
    )


def create_webhook_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.post(
        "/webhooks/github",
        response_model=WebhookResponse,
        responses={
            202: {"model": WebhookResponse, "description": "Delivery and run were persisted."},
            400: {"model": WebhookErrorResponse, "description": "Invalid headers or payload."},
            401: {"model": WebhookErrorResponse, "description": "Missing or invalid signature."},
            413: {"model": WebhookErrorResponse, "description": "Request body exceeds the supported size."},
            503: {"model": WebhookErrorResponse, "description": "Required service configuration is unavailable."},
        },
        tags=["webhooks"],
    )
    async def receive_github_webhook(request: Request) -> WebhookResponse | JSONResponse:
        secret = settings.github_webhook_secret
        if not secret:
            return _error(
                503,
                "webhook_not_configured",
                "GitHub webhook intake is not configured on this server.",
            )

        signature = request.headers.get("X-Hub-Signature-256")
        event = request.headers.get("X-GitHub-Event")
        raw_delivery_id = request.headers.get("X-GitHub-Delivery")

        if not event or not event.strip():
            return _error(400, "missing_header", "Required header X-GitHub-Event is missing.")
        if raw_delivery_id is None:
            return _error(400, "missing_header", "Required header X-GitHub-Delivery is missing.")

        delivery_id = raw_delivery_id
        if (
            not delivery_id.strip()
            or delivery_id != delivery_id.strip()
            or len(delivery_id) > MAX_DELIVERY_ID_LENGTH
        ):
            return _error(
                400,
                "invalid_delivery_id",
                f"X-GitHub-Delivery must contain 1 to {MAX_DELIVERY_ID_LENGTH} characters.",
            )

        if signature is None:
            return _error(401, "invalid_signature", "A valid X-Hub-Signature-256 header is required.")

        try:
            raw_body = await _read_bounded_body(request)
        except ValueError:
            return _error(400, "invalid_content_length", "Content-Length must be a non-negative integer.")
        if raw_body is None:
            return _error(413, "payload_too_large", "Webhook request body exceeds the 25 MB limit.")
        if not _signature_is_valid(signature, secret, raw_body):
            return _error(401, "invalid_signature", "Webhook signature is invalid.")

        try:
            payload = json.loads(raw_body, parse_constant=_reject_nonstandard_json_constant)
        except (ValueError, UnicodeDecodeError):
            return _error(400, "malformed_json", "Request body must contain valid JSON.")

        if not isinstance(payload, dict):
            return _error(400, "invalid_payload", "Webhook JSON payload must be an object.")

        normalized_event = event.strip()
        if normalized_event in {"installation", "installation_repositories"}:
            action = payload.get("action")
            installation = payload.get("installation")
            if not isinstance(installation, dict):
                return _error(400, "invalid_payload", "Installation webhook payload is incomplete.")
            try:
                installation_id = _positive_integer(installation.get("id"), "installation.id")
            except PayloadValidationError as error:
                return _error(400, "invalid_payload", str(error))
            assert installation_id is not None
            repository_ids: set[int] | None = None
            should_detach_all = normalized_event == "installation" and action in {"deleted", "suspend"}
            if normalized_event == "installation_repositories" and action == "removed":
                removed = payload.get("repositories_removed")
                if not isinstance(removed, list):
                    return _error(400, "invalid_payload", "repositories_removed must be a list.")
                repository_ids = set()
                try:
                    for entry in removed:
                        if not isinstance(entry, dict):
                            raise PayloadValidationError("repositories_removed entries must be objects.")
                        repository_ids.add(int(_positive_integer(entry.get("id"), "repository.id") or 0))
                except (PayloadValidationError, TypeError, ValueError) as error:
                    return _error(400, "invalid_payload", str(error))
            if should_detach_all or repository_ids is not None:
                revocation_session_factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
                if revocation_session_factory is None:
                    return _error(503, "database_not_configured", "Installation revocation requires the database.")
                try:
                    await detach_installation_repositories(
                        revocation_session_factory,
                        github_installation_id=installation_id,
                        github_repository_ids=repository_ids,
                    )
                except SQLAlchemyError:
                    return _error(503, "persistence_failed", "Installation access could not be updated; retry the delivery.")
                return WebhookResponse(
                    status="accepted",
                    event=normalized_event,
                    delivery_id=delivery_id,
                    message="Repository App access was updated; existing analysis history was retained.",
                )
            return WebhookResponse(
                status="ignored",
                event=normalized_event,
                delivery_id=delivery_id,
                message="No repository access revocation was present in this event.",
            )

        if normalized_event != "pull_request":
            return WebhookResponse(
                status="ignored",
                event=normalized_event,
                delivery_id=delivery_id,
                message="Event type is not supported; no analysis was run.",
            )

        try:
            pull_request = _pull_request_record(payload)
        except PayloadValidationError as error:
            return _error(400, "invalid_payload", str(error))

        session_factory: async_sessionmaker[AsyncSession] | None = (
            request.app.state.session_factory
        )
        if session_factory is None:
            return _error(
                503,
                "database_not_configured",
                "Pull-request intake requires DOCDRIFT_DATABASE_URL to be configured.",
            )

        if pull_request.github_repository_id is None or pull_request.installation_id is None:
            return WebhookResponse(
                status="ignored",
                event=normalized_event,
                delivery_id=delivery_id,
                message="The repository is not connected for DocDrift monitoring.",
            )
        try:
            monitored = await github_repository_is_monitored(
                session_factory,
                github_repository_id=pull_request.github_repository_id,
                github_installation_id=pull_request.installation_id,
            )
        except SQLAlchemyError:
            return _error(503, "authorization_check_failed", "Repository monitoring status could not be checked.")
        if not monitored:
            return WebhookResponse(
                status="ignored",
                event=normalized_event,
                delivery_id=delivery_id,
                message="The repository is not connected for DocDrift monitoring.",
            )

        try:
            result: PersistenceResult = await persist_pull_request(
                session_factory,
                delivery_id=delivery_id,
                pull_request=pull_request,
            )
        except (SQLAlchemyError, RuntimeError):
            return _error(
                503,
                "persistence_failed",
                "Webhook delivery could not be durably recorded; retry the delivery.",
            )

        if result.run_id is None:
            logger.error("persisted_delivery_missing_run")
            return _error(
                503,
                "persisted_run_missing",
                "The persisted webhook has no corresponding run; retry the delivery.",
            )

        redis_pool: ArqRedis | None = request.app.state.redis_pool
        if redis_pool is None:
            return _error(
                503,
                "redis_not_configured",
                "Pull-request intake requires DOCDRIFT_REDIS_URL to be configured.",
            )

        try:
            submitted = await enqueue_run(redis_pool, result.run_id)
        except Exception as error:  # noqa: BLE001 - failure-containment boundary: return a safe retryable queue error without exposing the exception
            # Do not log exception text: Redis clients may include connection details.
            logger.error(
                "run_queue_submission_failed",
                extra={"run_id": result.run_id, "error_type": type(error).__name__},
            )
            return _error(
                503,
                "queue_unavailable",
                "The run was persisted but could not be queued; retry the webhook delivery.",
            )

        if result.duplicate_delivery and not submitted:
            return WebhookResponse(
                status="duplicate",
                event=normalized_event,
                delivery_id=delivery_id,
                message="Webhook delivery was already recorded; no additional run was created.",
            )

        return JSONResponse(
            status_code=202,
            content=WebhookResponse(
                status="accepted",
                event=normalized_event,
                delivery_id=delivery_id,
                message="Webhook delivery and run were persisted and queued; analysis has not run.",
            ).model_dump(),
        )

    return router
