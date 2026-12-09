"""GitHub OAuth session and repository-authorized feedback API."""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .config import Settings
from .feedback import FeedbackIdempotencyConflict, record_feedback
from .github_installations import (
    GitHubInstallationClient,
    GitHubInstallationSyncError,
    GitHubRepository,
)
from .models import (
    AnalysisFinding,
    DashboardSession,
    FeedbackCategory,
    FeedbackEvent,
    Installation,
    PublishedSuggestion,
    Repository,
    RepositoryConnection,
    Run,
)
from .monitoring import (
    replace_user_repository_connections,
    user_has_repository_connection,
)
from .repository_sync import RepositorySyncConflict, persist_repository_sync

SESSION_COOKIE = "docdrift_session"
CSRF_COOKIE = "docdrift_csrf"
SESSION_TTL = timedelta(hours=8)
MAX_PAGE_SIZE = 100
_SAFE_GITHUB_OAUTH_ERRORS = frozenset(
    {
        "bad_verification_code",
        "incorrect_client_credentials",
        "redirect_uri_mismatch",
        "application_suspended",
        "unsupported_grant_type",
    }
)
logger = logging.getLogger(__name__)


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["fix_accepted", "fix_rejected", "false_positive"]
    idempotency_key: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")
    reason: str | None = Field(default=None, max_length=4000)


class FeedbackResponse(BaseModel):
    id: int
    finding_id: int
    run_id: int
    repository_id: int
    suggestion_id: int | None
    category: str
    reason: str | None
    actor_github_user_id: int | None
    created_at: datetime


class FeedbackPage(BaseModel):
    items: list[FeedbackResponse]
    limit: int
    offset: int


class MetricsResponse(BaseModel):
    accepted_fixes: int
    rejected_fixes: int
    false_positives: int
    pending_suggestions: int
    numerator: int
    denominator: int
    acceptance_rate: float | None


class SessionResponse(BaseModel):
    github_login: str
    github_user_id: int
    expires_at: datetime
    github_app_install_url: str | None


class RepositoryResponse(BaseModel):
    id: int
    full_name: str


class AvailableRepositoryResponse(RepositoryResponse):
    is_private: bool
    connected: bool


class RepositoryConnectionSelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository_ids: list[int] = Field(max_length=10_000)


class RepositoryConnectionSelectionResponse(BaseModel):
    connected_repositories: int


class RepositorySyncResponse(BaseModel):
    synced_installations: int
    synced_repositories: int


class RunListItem(BaseModel):
    id: int
    repository_id: int
    pull_request_number: int
    head_sha: str
    base_sha: str | None
    status: str
    publication_status: str
    created_at: datetime
    findings_count: int
    false_count: int
    unverifiable_count: int


class EvidenceResponse(BaseModel):
    path: str
    line: int
    snippet: str


class SuggestionResponse(BaseModel):
    id: int
    publication_status: str
    document_path: str
    document_line: int
    head_sha: str
    published_at: datetime | None
    original_text: str | None
    replacement_text: str | None


class FindingResponse(BaseModel):
    id: int
    claim_id: str
    claim_type: str
    subject: str
    claim_text: str
    document_path: str
    document_line: int
    verdict: str
    explanation: str
    verification_method: str
    deterministic: bool
    ignored: bool
    ignore_reason: str | None
    evidence: list[EvidenceResponse]
    suggestions: list[SuggestionResponse]


class RunDetailResponse(RunListItem):
    findings: list[FindingResponse]


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _fernet(settings: Settings) -> Fernet:
    key = settings.dashboard_session_encryption_key
    if key is None:
        raise HTTPException(503, "Dashboard authentication is not configured.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as error:
        raise HTTPException(503, "Dashboard authentication is not configured.") from error


def _state(settings: Settings, nonce: str, issued: int) -> str:
    key = settings.dashboard_session_encryption_key
    if key is None:
        raise HTTPException(503, "Dashboard authentication is not configured.")
    mac = hmac.new(key.encode("utf-8"), f"{nonce}.{issued}".encode(), hashlib.sha256).hexdigest()
    return f"{nonce}.{issued}.{mac}"


def _valid_state(settings: Settings, value: str, now: int | None = None) -> bool:
    try:
        nonce, issued_text, mac = value.split(".", 2)
        issued = int(issued_text)
        expected = _state(settings, nonce, issued).rsplit(".", 1)[1]
        current = int(time.time()) if now is None else now
        return 0 <= current - issued <= 600 and hmac.compare_digest(
            mac.encode("utf-8"), expected.encode("ascii")
        )
    except (ValueError, HTTPException):
        return False


def _oauth_state_cookie_path(settings: Settings) -> str:
    """Scope OAuth state to the callback path, including an optional proxy prefix."""
    callback_path = urlsplit(settings.dashboard_oauth_redirect_uri).path.rstrip("/")
    parent = callback_path.rsplit("/", 1)[0]
    return parent or "/"


def _log_oauth_callback_failure(
    *, stage: str, reason: str, upstream_status: int | None = None
) -> None:
    """Log fixed diagnostic labels and status only, never request secrets."""
    logger.warning(
        "oauth_callback_failed stage=%s reason=%s upstream_status=%s",
        stage,
        reason,
        upstream_status,
    )


def _oauth_frontend_redirect(settings: Settings, auth_error: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{settings.dashboard_origin.rstrip('/')}?{urlencode({'auth_error': auth_error})}",
        status_code=303,
    )
    response.delete_cookie("docdrift_oauth_state", path=_oauth_state_cookie_path(settings))
    return response


def _configured(settings: Settings) -> bool:
    if not (
        settings.github_oauth_client_id
        and settings.github_oauth_client_secret
        and settings.dashboard_session_encryption_key
        and (settings.dashboard_oauth_redirect_uri.startswith("https://")
             or settings.dashboard_cookie_secure is False)
    ):
        return False
    try:
        Fernet(settings.dashboard_session_encryption_key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return False
    return True


async def _get_session(request: Request) -> tuple[DashboardSession, str]:
    settings: Settings = request.app.state.settings
    session_factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    raw = request.cookies.get(SESSION_COOKIE)
    if session_factory is None or not raw or len(raw) > 128:
        raise HTTPException(401, "Authentication required.")
    async with session_factory() as session:
        record = await session.scalar(
            select(DashboardSession).where(
                DashboardSession.token_hash == _digest(raw),
                DashboardSession.expires_at > datetime.now(UTC),
            )
        )
        if record is None:
            raise HTTPException(401, "Authentication required.")
        try:
            token = _fernet(settings).decrypt(record.encrypted_access_token.encode()).decode()
        except (InvalidToken, UnicodeDecodeError, HTTPException):
            raise HTTPException(401, "Authentication required.") from None
        return record, token


async def _csrf(request: Request, x_csrf_token: Annotated[str | None, Header()] = None) -> None:
    cookie = request.cookies.get(CSRF_COOKIE)
    if (
        not cookie
        or not x_csrf_token
        or not hmac.compare_digest(cookie.encode("utf-8"), x_csrf_token.encode("utf-8"))
    ):
        raise HTTPException(403, "CSRF validation failed.")
    record, _ = await _get_session(request)
    if not hmac.compare_digest(record.csrf_token_hash, _digest(cookie)):
        raise HTTPException(403, "CSRF validation failed.")


async def _logout_csrf(
    request: Request, x_csrf_token: Annotated[str | None, Header()] = None
) -> int | None:
    """Validate logout's double-submit token, including for expired sessions."""
    cookie = request.cookies.get(CSRF_COOKIE)
    if (
        not cookie
        or not x_csrf_token
        or not hmac.compare_digest(cookie.encode("utf-8"), x_csrf_token.encode("utf-8"))
    ):
        raise HTTPException(403, "CSRF validation failed.")

    raw = request.cookies.get(SESSION_COOKIE, "")
    factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    if factory is None:
        raise HTTPException(503, "Database is unavailable.")
    if not raw or len(raw) > 128:
        return None
    async with factory() as session:
        record = await session.scalar(
            select(DashboardSession).where(DashboardSession.token_hash == _digest(raw))
        )
    if record is None:
        return None
    if not hmac.compare_digest(record.csrf_token_hash, _digest(cookie)):
        raise HTTPException(403, "CSRF validation failed.")
    return record.id


async def _authorized_repository(
    request: Request, repository_id: int, token: str, github_user_id: int
) -> Repository:
    session_factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    assert session_factory is not None
    async with session_factory() as session:
        repo = await session.scalar(
            select(Repository).where(
                Repository.id == repository_id,
                Repository.github_repository_id.is_not(None),
                Repository.installation_id.is_not(None),
            )
        )
        if repo is None:
            raise HTTPException(404, "Resource not found.")
        github_id = repo.github_repository_id
    if not await user_has_repository_connection(
        session_factory, github_user_id=github_user_id, repository_id=repository_id
    ):
        raise HTTPException(404, "Resource not found.")
    settings: Settings = request.app.state.settings
    try:
        authorized_installations = await GitHubInstallationClient(
            settings.github_app_id,
            settings.github_app_private_key,
            client_factory=request.app.state.github_http_client_factory,
        ).synchronize(token)
    except GitHubInstallationSyncError:
        raise HTTPException(503, "Repository authorization could not be checked.") from None
    if not any(
        repository.github_repository_id == github_id
        and repository.github_repository_id in installation.authorized_repository_ids
        for installation in authorized_installations
        for repository in installation.repositories
    ):
        raise HTTPException(404, "Resource not found.")
    return repo


async def _sync_inventory_for_user(
    request: Request, oauth_token: str
) -> tuple[dict[int, GitHubRepository], tuple[int, ...]]:
    """Refresh the App inventory and return only repositories also visible to this user."""
    factory = request.app.state.session_factory
    if factory is None:
        raise HTTPException(503, "Repository synchronization is unavailable.")
    settings: Settings = request.app.state.settings
    client = GitHubInstallationClient(
        settings.github_app_id,
        settings.github_app_private_key,
        client_factory=request.app.state.github_http_client_factory,
    )
    try:
        installations = await client.synchronize(oauth_token)
        await persist_repository_sync(factory, installations)
    except GitHubInstallationSyncError as error:
        logger.warning(
            "dashboard_repository_sync_failed operation=%s upstream_status=%s upstream_detail=%s diagnostic_code=%s",
            error.operation,
            error.status_code,
            error.upstream_detail,
            error.diagnostic_code,
            extra={
                "operation": error.operation,
                "upstream_status": error.status_code,
                "upstream_detail": error.upstream_detail,
                "diagnostic_code": error.diagnostic_code,
            },
        )
        raise HTTPException(
            503,
            "GitHub repository access could not be checked. Verify the OAuth session and App configuration, then retry.",
        ) from None
    except (RepositorySyncConflict, SQLAlchemyError) as error:
        logger.error(
            "dashboard_repository_sync_persistence_failed error_type=%s",
            type(error).__name__,
            extra={"error_type": type(error).__name__},
        )
        raise HTTPException(503, "Repository synchronization failed. Please retry.") from None
    repositories = {
        repository.github_repository_id: repository
        for installation in installations
        for repository in installation.repositories
        if repository.github_repository_id in installation.authorized_repository_ids
    }
    installation_ids = tuple(item.github_installation_id for item in installations)
    return repositories, installation_ids


def create_dashboard_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/auth/session", response_model=SessionResponse, tags=["dashboard-auth"])
    async def current_session(request: Request) -> SessionResponse:
        record, _ = await _get_session(request)
        return SessionResponse(
            github_login=record.github_login,
            github_user_id=record.github_user_id,
            expires_at=record.expires_at,
            github_app_install_url=(
                f"https://github.com/apps/{settings.github_app_slug}/installations/new"
                if settings.github_app_slug
                else None
            ),
        )

    @router.get("/repositories", response_model=list[RepositoryResponse], tags=["dashboard"])
    async def repositories(request: Request) -> list[RepositoryResponse]:
        authenticated, token = await _get_session(request)
        factory = request.app.state.session_factory
        if factory is None:
            raise HTTPException(503, "Database is unavailable.")
        authorized_repositories_by_id, authorized_installation_ids = await _sync_inventory_for_user(
            request, token
        )
        if not authorized_repositories_by_id:
            return []
        async with factory() as session:
            rows = await session.scalars(
                select(Repository)
                .join(Installation, Repository.installation_id == Installation.id)
                .join(RepositoryConnection, RepositoryConnection.repository_id == Repository.id)
                .where(
                    RepositoryConnection.github_user_id == authenticated.github_user_id,
                    Repository.github_repository_id.is_not(None),
                    Repository.installation_id.is_not(None),
                    Repository.github_repository_id.in_(authorized_repositories_by_id),
                    Installation.github_installation_id.in_(authorized_installation_ids),
                )
                .order_by(Repository.full_name, Repository.id)
            )
            candidates = list(rows)
        # Intersect the current app installation inventory with the live OAuth-user
        # repository list, then return only repositories present in both sources.
        return [
            RepositoryResponse(
                id=candidate.id,
                full_name=authorized_repositories_by_id[candidate.github_repository_id].full_name,
            )
            for candidate in candidates
            if candidate.github_repository_id in authorized_repositories_by_id
        ]

    @router.post(
        "/repositories/sync",
        response_model=RepositorySyncResponse,
        tags=["dashboard"],
    )
    async def synchronize_repositories(
        request: Request,
        authenticated: Annotated[tuple[DashboardSession, str], Depends(_get_session)],
        _: Annotated[None, Depends(_csrf)],
    ) -> RepositorySyncResponse:
        """Sync installations the current OAuth user is authorized to access."""
        oauth_token = authenticated[1]
        session_factory = request.app.state.session_factory
        if session_factory is None:
            raise HTTPException(503, "Repository synchronization is unavailable.")
        repositories_by_id, installation_ids = await _sync_inventory_for_user(request, oauth_token)
        return RepositorySyncResponse(
            synced_installations=len(installation_ids),
            synced_repositories=len(repositories_by_id),
        )

    @router.get(
        "/repositories/available",
        response_model=list[AvailableRepositoryResponse],
        tags=["dashboard"],
    )
    async def available_repositories(request: Request) -> list[AvailableRepositoryResponse]:
        authenticated, token = await _get_session(request)
        repositories_by_id, _ = await _sync_inventory_for_user(request, token)
        if not repositories_by_id:
            return []
        factory = request.app.state.session_factory
        async with factory() as session:
            rows = await session.scalars(
                select(Repository)
                .join(Installation, Repository.installation_id == Installation.id)
                .where(
                    Repository.github_repository_id.in_(repositories_by_id),
                    Repository.installation_id.is_not(None),
                )
                .order_by(Repository.full_name, Repository.id)
            )
            candidates = list(rows)
            connected_ids = set(await session.scalars(
                select(RepositoryConnection.repository_id).where(
                    RepositoryConnection.github_user_id == authenticated.github_user_id,
                    RepositoryConnection.repository_id.in_([item.id for item in candidates]),
                )
            )) if candidates else set()
        return [
            AvailableRepositoryResponse(
                id=repository.id,
                full_name=repositories_by_id[repository.github_repository_id].full_name,
                is_private=repository.is_private,
                connected=repository.id in connected_ids,
            )
            for repository in candidates
            if repository.github_repository_id in repositories_by_id
        ]

    @router.put(
        "/repositories/connections",
        response_model=RepositoryConnectionSelectionResponse,
        tags=["dashboard"],
    )
    async def save_repository_connections(
        body: RepositoryConnectionSelectionRequest,
        request: Request,
        authenticated: Annotated[tuple[DashboardSession, str], Depends(_get_session)],
        _: Annotated[None, Depends(_csrf)],
    ) -> RepositoryConnectionSelectionResponse:
        if len(body.repository_ids) != len(set(body.repository_ids)):
            raise HTTPException(422, "Repository selection contains duplicate entries.")
        inventory = await _sync_inventory_for_user(request, authenticated[1])
        repositories_by_id = inventory[0]
        factory = request.app.state.session_factory
        if factory is None:
            raise HTTPException(503, "Repository connections are unavailable.")
        async with factory() as session:
            rows = await session.scalars(
                select(Repository.id).where(
                    Repository.id.in_(body.repository_ids) if body.repository_ids else Repository.id == -1,
                    Repository.github_repository_id.in_(repositories_by_id) if repositories_by_id else Repository.id == -1,
                    Repository.installation_id.is_not(None),
                )
            )
            valid_ids = set(rows)
        if valid_ids != set(body.repository_ids):
            raise HTTPException(404, "A selected repository is not currently available to your account and the DocDrift App.")
        try:
            connected = await replace_user_repository_connections(
                factory,
                github_user_id=authenticated[0].github_user_id,
                repository_ids=body.repository_ids,
                available_repository_ids=valid_ids,
            )
        except ValueError:
            raise HTTPException(404, "A selected repository is no longer available.") from None
        return RepositoryConnectionSelectionResponse(connected_repositories=connected)

    @router.delete(
        "/repositories/{repository_id}/connection",
        status_code=204,
        tags=["dashboard"],
    )
    async def disconnect_repository(
        repository_id: int,
        request: Request,
        authenticated: Annotated[tuple[DashboardSession, str], Depends(_get_session)],
        _: Annotated[None, Depends(_csrf)],
    ) -> Response:
        factory = request.app.state.session_factory
        if factory is None:
            raise HTTPException(503, "Repository connections are unavailable.")
        async with factory() as session, session.begin():
            result = await session.execute(
                delete(RepositoryConnection).where(
                    RepositoryConnection.github_user_id == authenticated[0].github_user_id,
                    RepositoryConnection.repository_id == repository_id,
                )
            )
        if not result.rowcount:
            raise HTTPException(404, "Resource not found.")
        return Response(status_code=204)

    @router.get(
        "/repositories/{repository_id}/runs",
        response_model=list[RunListItem],
        tags=["dashboard"],
    )
    async def repository_runs(
        repository_id: int,
        request: Request,
        limit: int = 50,
        offset: int = 0,
    ) -> list[RunListItem]:
        authenticated, token = await _get_session(request)
        await _authorized_repository(request, repository_id, token, authenticated.github_user_id)
        if not 1 <= limit <= MAX_PAGE_SIZE or offset < 0:
            raise HTTPException(422, "Invalid pagination parameters.")
        factory = request.app.state.session_factory
        async with factory() as session:
            rows = await session.scalars(
                select(Run)
                .where(Run.repository_id == repository_id)
                .order_by(Run.created_at.desc(), Run.id.desc())
                .limit(limit)
                .offset(offset)
            )
            runs = list(rows)
            output: list[RunListItem] = []
            for run in runs:
                findings = list(await session.scalars(
                    select(AnalysisFinding).where(AnalysisFinding.run_id == run.id)
                ))
                active = [item for item in findings if not item.ignored]
                output.append(RunListItem(
                    id=run.id,
                    repository_id=run.repository_id,
                    pull_request_number=run.pull_request_number,
                    head_sha=run.head_sha,
                    base_sha=run.base_sha,
                    status=str(run.status),
                    publication_status=run.publication_status,
                    created_at=run.created_at,
                    findings_count=len(active),
                    false_count=sum(item.verdict == "false" for item in active),
                    unverifiable_count=sum(item.verdict == "unverifiable" for item in active),
                ))
        return output

    @router.get("/runs/{run_id}", response_model=RunDetailResponse, tags=["dashboard"])
    async def run_detail(run_id: int, request: Request) -> RunDetailResponse:
        authenticated, token = await _get_session(request)
        factory = request.app.state.session_factory
        async with factory() as session:
            run = await session.get(Run, run_id)
            if run is None:
                raise HTTPException(404, "Resource not found.")
            repository_id = run.repository_id
            findings = list(await session.scalars(
                select(AnalysisFinding)
                .where(AnalysisFinding.run_id == run_id)
                .order_by(AnalysisFinding.document_path, AnalysisFinding.document_line, AnalysisFinding.id)
            ))
            suggestions = list(await session.scalars(
                select(PublishedSuggestion)
                .where(PublishedSuggestion.run_id == run_id)
                .order_by(PublishedSuggestion.id)
            ))
        await _authorized_repository(request, repository_id, token, authenticated.github_user_id)
        active = [item for item in findings if not item.ignored]
        suggestion_map: dict[int, list[SuggestionResponse]] = {}
        for item in suggestions:
            suggestion_map.setdefault(item.finding_id, []).append(SuggestionResponse(
                id=item.id,
                publication_status=item.publication_status,
                document_path=item.document_path,
                document_line=item.document_line,
                head_sha=item.head_sha,
                published_at=item.published_at,
                original_text=(item.original_text if item.publication_status == "published" else None),
                replacement_text=(item.replacement_text if item.publication_status == "published" else None),
            ))
        details = [FindingResponse(
            id=item.id,
            claim_id=item.claim_id,
            claim_type=item.claim_type,
            subject=item.subject,
            claim_text=item.claim_text,
            document_path=item.document_path,
            document_line=item.document_line,
            verdict=item.verdict,
            explanation=item.explanation,
            verification_method=item.verification_method,
            deterministic=item.deterministic,
            ignored=item.ignored,
            ignore_reason=item.ignore_reason,
            evidence=[EvidenceResponse.model_validate(entry) for entry in item.evidence],
            suggestions=suggestion_map.get(item.id, []),
        ) for item in findings]
        return RunDetailResponse(
            id=run.id,
            repository_id=run.repository_id,
            pull_request_number=run.pull_request_number,
            head_sha=run.head_sha,
            base_sha=run.base_sha,
            status=str(run.status),
            publication_status=run.publication_status,
            created_at=run.created_at,
            findings_count=len(active),
            false_count=sum(item.verdict == "false" for item in active),
            unverifiable_count=sum(item.verdict == "unverifiable" for item in active),
            findings=details,
        )

    @router.get("/auth/github/login", tags=["dashboard-auth"])
    async def login() -> Response:
        if not _configured(settings):
            raise HTTPException(503, "Dashboard authentication is not configured.")
        nonce = secrets.token_urlsafe(32)
        state = _state(settings, nonce, int(time.time()))
        response = RedirectResponse(
            "https://github.com/login/oauth/authorize?"
            + urlencode({
                "client_id": settings.github_oauth_client_id,
                "redirect_uri": settings.dashboard_oauth_redirect_uri,
                "state": state,
            }),
            status_code=302,
        )
        state_cookie_path = _oauth_state_cookie_path(settings)
        response.set_cookie("docdrift_oauth_state", state, max_age=600, httponly=True,
                            secure=settings.dashboard_cookie_secure, samesite="lax", path=state_cookie_path)
        return response

    @router.get("/auth/github/callback", tags=["dashboard-auth"])
    async def callback(
        request: Request,
        code: Annotated[str | None, Query(max_length=2048)] = None,
        state: Annotated[str | None, Query(max_length=1024)] = None,
        error: Annotated[str | None, Query(max_length=128)] = None,
    ) -> Response:
        if not _configured(settings):
            raise HTTPException(503, "Dashboard authentication is not configured.")
        cookie_state = request.cookies.get("docdrift_oauth_state", "")
        if (
            not state
            or not hmac.compare_digest(cookie_state.encode("utf-8"), state.encode("utf-8"))
            or not _valid_state(settings, state)
        ):
            _log_oauth_callback_failure(stage="state_validation", reason="invalid_or_expired")
            return _oauth_frontend_redirect(settings, "failed")
        if error is not None or code is None:
            reason = "authorization_cancelled" if error == "access_denied" else "provider_error"
            _log_oauth_callback_failure(stage="authorization", reason=reason)
            return _oauth_frontend_redirect(
                settings, "cancelled" if reason == "authorization_cancelled" else "failed"
            )
        client_factory = request.app.state.github_http_client_factory
        async with client_factory(timeout=httpx.Timeout(5), follow_redirects=False) as client:
            try:
                token_result = await client.post(
                    "https://github.com/login/oauth/access_token",
                    headers={"Accept": "application/json"},
                    json={
                        "client_id": settings.github_oauth_client_id,
                        "client_secret": settings.github_oauth_client_secret,
                        "code": code,
                        "redirect_uri": settings.dashboard_oauth_redirect_uri,
                    },
                )
            except httpx.HTTPError as upstream_error:
                status = (
                    upstream_error.response.status_code
                    if isinstance(upstream_error, httpx.HTTPStatusError)
                    else None
                )
                _log_oauth_callback_failure(
                    stage="token_exchange",
                    reason=(
                        "timeout"
                        if isinstance(upstream_error, httpx.TimeoutException)
                        else "request_failed"
                    ),
                    upstream_status=status,
                )
                return _oauth_frontend_redirect(settings, "failed")
            token_status = token_result.status_code
            if not 200 <= token_status < 300:
                _log_oauth_callback_failure(
                    stage="token_exchange", reason="http_error", upstream_status=token_status
                )
                return _oauth_frontend_redirect(settings, "failed")
            try:
                token_body = token_result.json()
            except (ValueError, TypeError):
                _log_oauth_callback_failure(
                    stage="token_exchange", reason="invalid_json", upstream_status=token_status
                )
                return _oauth_frontend_redirect(settings, "failed")
            if not isinstance(token_body, dict):
                _log_oauth_callback_failure(
                    stage="token_exchange", reason="invalid_response", upstream_status=token_status
                )
                return _oauth_frontend_redirect(settings, "failed")
            provider_error = token_body.get("error")
            if isinstance(provider_error, str):
                safe_error = (
                    provider_error
                    if provider_error in _SAFE_GITHUB_OAUTH_ERRORS
                    else "provider_rejected_request"
                )
                _log_oauth_callback_failure(
                    stage="token_exchange", reason=safe_error, upstream_status=token_status
                )
                return _oauth_frontend_redirect(settings, "failed")
            access_token = token_body.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                _log_oauth_callback_failure(
                    stage="token_exchange", reason="access_token_missing", upstream_status=token_status
                )
                return _oauth_frontend_redirect(settings, "failed")

            try:
                identity = await client.get(
                    "https://api.github.com/user",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/vnd.github+json",
                    },
                )
            except httpx.HTTPError as identity_error:
                status = (
                    identity_error.response.status_code
                    if isinstance(identity_error, httpx.HTTPStatusError)
                    else None
                )
                _log_oauth_callback_failure(
                    stage="github_identity",
                    reason=(
                        "timeout"
                        if isinstance(identity_error, httpx.TimeoutException)
                        else "request_failed"
                    ),
                    upstream_status=status,
                )
                return _oauth_frontend_redirect(settings, "failed")
            identity_status = identity.status_code
            if not 200 <= identity_status < 300:
                _log_oauth_callback_failure(
                    stage="github_identity", reason="http_error", upstream_status=identity_status
                )
                return _oauth_frontend_redirect(settings, "failed")
            try:
                user = identity.json()
            except (ValueError, TypeError):
                _log_oauth_callback_failure(
                    stage="github_identity", reason="invalid_json", upstream_status=identity_status
                )
                return _oauth_frontend_redirect(settings, "failed")
            if not isinstance(user, dict):
                _log_oauth_callback_failure(
                    stage="github_identity", reason="invalid_response", upstream_status=identity_status
                )
                return _oauth_frontend_redirect(settings, "failed")
            user_id, login_name = user.get("id"), user.get("login")
            if (
                isinstance(user_id, bool)
                or not isinstance(user_id, int)
                or user_id < 1
                or not isinstance(login_name, str)
                or not login_name
                or len(login_name) > 255
            ):
                _log_oauth_callback_failure(
                    stage="github_identity", reason="invalid_identity", upstream_status=identity_status
                )
                return _oauth_frontend_redirect(settings, "failed")
        factory = request.app.state.session_factory
        if factory is None:
            raise HTTPException(503, "Database is unavailable.")
        session_token, csrf_token = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
        try:
            async with factory() as session, session.begin():
                session.add(DashboardSession(
                    token_hash=_digest(session_token), github_user_id=user_id, github_login=login_name,
                    encrypted_access_token=_fernet(settings).encrypt(access_token.encode()).decode(),
                    csrf_token_hash=_digest(csrf_token), expires_at=datetime.now(UTC) + SESSION_TTL,
                ))
        except SQLAlchemyError as database_error:
            _log_oauth_callback_failure(
                stage="session_persistence", reason=type(database_error).__name__
            )
            raise HTTPException(503, "Dashboard session could not be created.") from None
        response = RedirectResponse(settings.dashboard_origin.rstrip("/"), status_code=303)
        response.delete_cookie("docdrift_oauth_state", path=_oauth_state_cookie_path(settings))
        response.set_cookie(SESSION_COOKIE, session_token, max_age=int(SESSION_TTL.total_seconds()),
                            httponly=True, secure=settings.dashboard_cookie_secure, samesite="lax", path="/")
        response.set_cookie(CSRF_COOKIE, csrf_token, max_age=int(SESSION_TTL.total_seconds()),
                            httponly=False, secure=settings.dashboard_cookie_secure, samesite="lax", path="/")
        return response

    @router.post("/suggestions/{suggestion_id}/feedback", response_model=FeedbackResponse, tags=["feedback"])
    async def suggestion_feedback(suggestion_id: int, body: FeedbackRequest, request: Request,
                                  _check: None = Depends(_csrf)) -> FeedbackResponse:
        session_record, token = await _get_session(request)
        factory = request.app.state.session_factory
        async with factory() as session:
            suggestion = await session.scalar(select(PublishedSuggestion).where(
                PublishedSuggestion.id == suggestion_id,
                PublishedSuggestion.publication_status == "published",
            ))
        if suggestion is None:
            raise HTTPException(404, "Resource not found.")
        await _authorized_repository(request, suggestion.repository_id, token, session_record.github_user_id)
        if body.category == "false_positive":
            raise HTTPException(422, "Use the finding feedback endpoint for false-positive reports.")
        try:
            event = await record_feedback(
                factory, finding_id=suggestion.finding_id, run_id=suggestion.run_id,
                repository_id=suggestion.repository_id, suggestion_id=suggestion.id,
                category=FeedbackCategory(body.category),
                source="dashboard", source_event_id=f"{session_record.github_user_id}:{body.idempotency_key}",
                reason=body.reason, actor_github_user_id=session_record.github_user_id,
            )
        except FeedbackIdempotencyConflict:
            raise HTTPException(409, "Idempotency key was used for another feedback event.") from None
        return FeedbackResponse.model_validate(event, from_attributes=True)

    @router.post("/findings/{finding_id}/feedback", response_model=FeedbackResponse, tags=["feedback"])
    async def finding_feedback(finding_id: int, body: FeedbackRequest, request: Request,
                               _check: None = Depends(_csrf)) -> FeedbackResponse:
        session_record, token = await _get_session(request)
        factory = request.app.state.session_factory
        async with factory() as session:
            finding = await session.scalar(select(AnalysisFinding).where(AnalysisFinding.id == finding_id))
            if finding is None:
                raise HTTPException(404, "Resource not found.")
            run = await session.get(Run, finding.run_id)
            if run is None:
                raise HTTPException(404, "Resource not found.")
            repository_id = run.repository_id
        await _authorized_repository(request, repository_id, token, session_record.github_user_id)
        if body.category != "false_positive":
            raise HTTPException(422, "Accepted/rejected feedback requires a published suggestion.")
        try:
            event = await record_feedback(
                factory, finding_id=finding_id, run_id=run.id, repository_id=repository_id,
                suggestion_id=None, category=FeedbackCategory.FALSE_POSITIVE, source="dashboard",
                source_event_id=f"{session_record.github_user_id}:{body.idempotency_key}",
                reason=body.reason, actor_github_user_id=session_record.github_user_id,
            )
        except FeedbackIdempotencyConflict:
            raise HTTPException(409, "Idempotency key was used for another feedback event.") from None
        return FeedbackResponse.model_validate(event, from_attributes=True)

    @router.get("/findings/{finding_id}/feedback", response_model=FeedbackPage, tags=["feedback"])
    async def finding_feedback_list(finding_id: int, request: Request,
                                    limit: int = 50, offset: int = 0) -> FeedbackPage:
        authenticated, token = await _get_session(request)
        if not 1 <= limit <= MAX_PAGE_SIZE or offset < 0:
            raise HTTPException(422, "Invalid pagination parameters.")
        factory = request.app.state.session_factory
        async with factory() as session:
            finding = await session.scalar(select(AnalysisFinding).where(AnalysisFinding.id == finding_id))
            if finding is None:
                raise HTTPException(404, "Resource not found.")
            run = await session.get(Run, finding.run_id)
            if run is None:
                raise HTTPException(404, "Resource not found.")
            run_id, repository_id = run.id, run.repository_id
        await _authorized_repository(request, repository_id, token, authenticated.github_user_id)
        async with factory() as session:
            rows = await session.scalars(select(FeedbackEvent).where(
                FeedbackEvent.finding_id == finding_id,
                FeedbackEvent.run_id == run_id,
                FeedbackEvent.repository_id == repository_id,
            ).order_by(FeedbackEvent.created_at, FeedbackEvent.id).limit(limit).offset(offset))
            items = [FeedbackResponse.model_validate(item, from_attributes=True) for item in rows]
        return FeedbackPage(items=items, limit=limit, offset=offset)

    @router.get("/runs/{run_id}/feedback", response_model=FeedbackPage, tags=["feedback"])
    async def run_feedback(run_id: int, request: Request, limit: int = 50, offset: int = 0) -> FeedbackPage:
        authenticated, token = await _get_session(request)
        if not 1 <= limit <= MAX_PAGE_SIZE or offset < 0:
            raise HTTPException(422, "Invalid pagination parameters.")
        factory = request.app.state.session_factory
        async with factory() as session:
            run = await session.get(Run, run_id)
            if run is None:
                raise HTTPException(404, "Resource not found.")
            repo_id = run.repository_id
        await _authorized_repository(request, repo_id, token, authenticated.github_user_id)
        async with factory() as session:
            rows = await session.scalars(select(FeedbackEvent).where(
                FeedbackEvent.run_id == run_id, FeedbackEvent.repository_id == repo_id
            ).order_by(FeedbackEvent.created_at, FeedbackEvent.id).limit(limit).offset(offset))
            items = [FeedbackResponse.model_validate(item, from_attributes=True) for item in rows]
        return FeedbackPage(items=items, limit=limit, offset=offset)

    @router.get("/repositories/{repository_id}/feedback/metrics", response_model=MetricsResponse, tags=["feedback"])
    async def repository_metrics(repository_id: int, request: Request) -> MetricsResponse:
        authenticated, token = await _get_session(request)
        await _authorized_repository(request, repository_id, token, authenticated.github_user_id)
        factory = request.app.state.session_factory
        async with factory() as session:
            latest_decisions = select(
                FeedbackEvent.category.label("category"),
                func.row_number().over(
                    partition_by=FeedbackEvent.suggestion_id,
                    order_by=(FeedbackEvent.created_at.desc(), FeedbackEvent.id.desc()),
                ).label("decision_rank"),
            ).where(
                FeedbackEvent.repository_id == repository_id,
                FeedbackEvent.suggestion_id.is_not(None),
                FeedbackEvent.category.in_((FeedbackCategory.FIX_ACCEPTED, FeedbackCategory.FIX_REJECTED)),
            ).subquery()
            decisions = await session.execute(
                select(latest_decisions.c.category, func.count())
                .where(latest_decisions.c.decision_rank == 1)
                .group_by(latest_decisions.c.category)
            )
            counts = {category: int(count) for category, count in decisions}
            accepted = counts.get(FeedbackCategory.FIX_ACCEPTED, 0)
            rejected = counts.get(FeedbackCategory.FIX_REJECTED, 0)
            false_positives = int(await session.scalar(
                select(func.count(func.distinct(FeedbackEvent.finding_id))).where(
                    FeedbackEvent.repository_id == repository_id,
                    FeedbackEvent.category == FeedbackCategory.FALSE_POSITIVE,
                )
            ) or 0)
            pending_suggestions = int(await session.scalar(
                select(func.count(PublishedSuggestion.id)).where(
                    PublishedSuggestion.repository_id == repository_id,
                    PublishedSuggestion.publication_status == "published",
                    ~select(FeedbackEvent.id).where(
                        FeedbackEvent.suggestion_id == PublishedSuggestion.id,
                        FeedbackEvent.category.in_((FeedbackCategory.FIX_ACCEPTED, FeedbackCategory.FIX_REJECTED)),
                    ).exists(),
                )
            ) or 0)
        denominator = accepted + rejected
        return MetricsResponse(accepted_fixes=accepted, rejected_fixes=rejected,
                               false_positives=false_positives, pending_suggestions=pending_suggestions,
                               numerator=accepted,
                               denominator=denominator,
                               acceptance_rate=accepted / denominator if denominator else None)

    @router.post("/auth/logout", status_code=204, tags=["dashboard-auth"])
    async def logout(request: Request, response: Response,
                     session_id: Annotated[int | None, Depends(_logout_csrf)]) -> Response:
        factory = request.app.state.session_factory
        if session_id is not None:
            async with factory() as session, session.begin():
                current = await session.get(DashboardSession, session_id)
                if current is not None:
                    await session.delete(current)
        response.delete_cookie(SESSION_COOKIE, path="/")
        response.delete_cookie(CSRF_COOKIE, path="/")
        response.status_code = 204
        return response

    return router
