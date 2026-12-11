"""Environment-backed API settings."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from sqlalchemy.engine import make_url

DEFAULT_TITLE = "DocDrift API"
DEFAULT_VERSION = "0.1.0"
MAX_LLM_RUN_TOKEN_BUDGET = 100_000


def normalize_production_database_url(database_url: str) -> str:
    """Normalize Northflank's generated PostgreSQL URI for verified TLS."""
    # Northflank's POSTGRES_URI already has a query string (including
    # sslmode=require). Appending ``?sslmode=verify-full`` in a template does
    # not replace that query: the second question mark becomes part of the
    # final existing query value. Remove only this known, exact accidental
    # suffix when it follows an existing query string.
    appended_tls_suffix = "?sslmode=verify-full"
    had_appended_tls_suffix = False
    prefix, separator, _suffix = database_url.rpartition(appended_tls_suffix)
    if separator and "?" in prefix:
        database_url = prefix
        had_appended_tls_suffix = True

    url = make_url(database_url)
    host = url.host or ""
    private_host = (
        host in {"localhost", "127.0.0.1", "::1", "postgres"}
        or host.endswith(".railway.internal")
    )
    query = dict(url.query)
    mode = query.get("sslmode")
    if not private_host and mode == "require" and "ssl" not in query:
        query["sslmode"] = "verify-full"
        url = url.set(query=query)
        return url.render_as_string(hide_password=False)
    if (
        not private_host
        and had_appended_tls_suffix
        and mode is None
        and "ssl" not in query
    ):
        query["sslmode"] = "verify-full"
        url = url.set(query=query)
        return url.render_as_string(hide_password=False)
    return database_url


def _normalize_github_app_private_key(value: str | None) -> str | None:
    """Normalize supported GitHub App PEM environment/file representations."""
    if value is None or not value.strip():
        return None
    normalized = value.strip()
    if (
        len(normalized) >= 2
        and normalized[0] == normalized[-1]
        and normalized[0] in {"'", '"'}
    ):
        normalized = normalized[1:-1].strip()
    normalized = normalized.replace("\\n", "\n").replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.strip()

    if "\n" not in normalized:
        match = re.fullmatch(
            r"(?P<header>-----BEGIN (?P<kind>RSA PRIVATE KEY|PRIVATE KEY)-----)"
            r"\s*(?P<body>.*?)\s*"
            r"-----END (?P=kind)-----",
            normalized,
            flags=re.DOTALL,
        )
        if match is not None:
            body = re.sub(r"\s+", "", match.group("body"))
            wrapped_body = "\n".join(
                body[offset : offset + 64] for offset in range(0, len(body), 64)
            )
            normalized = (
                f"{match.group('header')}\n{wrapped_body}\n"
                f"-----END {match.group('kind')}-----\n"
            )
    return normalized


def _github_app_private_key_from_env() -> str | None:
    """Load the PEM from the configured path or inline environment variable."""
    path_value = os.getenv("DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH")
    if path_value and path_value.strip():
        try:
            contents = Path(path_value.strip()).expanduser().read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            raise ValueError(
                "DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH could not be read as UTF-8."
            ) from None
        key = _normalize_github_app_private_key(contents)
        if key is None:
            raise ValueError(
                "DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH contains no private key data."
            )
        return key
    return _normalize_github_app_private_key(
        os.getenv("DOCDRIFT_GITHUB_APP_PRIVATE_KEY")
    )


@dataclass(frozen=True)
class Settings:
    """Configuration required to initialize the API."""

    title: str = DEFAULT_TITLE
    version: str = DEFAULT_VERSION
    environment: str = "development"
    github_webhook_secret: str | None = field(default=None, repr=False)
    github_app_id: str | None = None
    github_app_slug: str | None = None
    github_app_private_key: str | None = field(default=None, repr=False)
    database_url: str | None = field(default=None, repr=False)
    redis_url: str | None = field(default=None, repr=False)
    llm_enabled: bool = False
    llm_provider: str = "anthropic"
    anthropic_api_key: str | None = field(default=None, repr=False)
    anthropic_verification_model: str = ""
    anthropic_fix_model: str = ""
    llm_timeout_seconds: float = 20.0
    llm_run_token_budget: int = 20_000
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""
    github_oauth_client_id: str | None = None
    github_oauth_client_secret: str | None = field(default=None, repr=False)
    dashboard_session_encryption_key: str | None = field(default=None, repr=False)
    dashboard_oauth_redirect_uri: str = "http://localhost:8000/auth/github/callback"
    dashboard_origin: str = "http://localhost:5173"
    dashboard_cookie_secure: bool = True

    def __post_init__(self) -> None:
        if self.environment not in {"development", "test", "production"}:
            raise ValueError("DOCDRIFT_ENVIRONMENT must be development, test, or production.")
        if self.github_app_slug is not None and not re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,98}[A-Za-z0-9])?", self.github_app_slug
        ):
            raise ValueError("DOCDRIFT_GITHUB_APP_SLUG must be a valid GitHub App slug.")
        if self.llm_provider not in {"anthropic", "ollama"}:
            raise ValueError("DOCDRIFT_LLM_PROVIDER must be 'anthropic' or 'ollama'.")
        if self.llm_provider == "ollama":
            ollama_url = urlsplit(self.ollama_base_url)
            if (
                ollama_url.scheme not in {"http", "https"}
                or not ollama_url.netloc
                or ollama_url.username is not None
                or ollama_url.password is not None
                or ollama_url.query
                or ollama_url.fragment
            ):
                raise ValueError("DOCDRIFT_OLLAMA_BASE_URL must be an absolute HTTP(S) URL.")
        origin = urlsplit(self.dashboard_origin)
        if (
            origin.scheme not in {"http", "https"}
            or not origin.netloc
            or origin.username is not None
            or origin.password is not None
            or origin.path not in {"", "/"}
            or origin.query
            or origin.fragment
        ):
            raise ValueError("Dashboard origin must be an absolute HTTP(S) origin without a path.")
        if (
            isinstance(self.llm_timeout_seconds, bool)
            or not isinstance(self.llm_timeout_seconds, (int, float))
            or not math.isfinite(self.llm_timeout_seconds)
            or not 0 < self.llm_timeout_seconds <= 60
        ):
            raise ValueError("LLM timeout must be greater than zero and at most 60 seconds.")
        if (
            isinstance(self.llm_run_token_budget, bool)
            or not isinstance(self.llm_run_token_budget, int)
            or not 1 <= self.llm_run_token_budget <= MAX_LLM_RUN_TOKEN_BUDGET
        ):
            raise ValueError(
                f"LLM run token budget must be between 1 and {MAX_LLM_RUN_TOKEN_BUDGET}."
            )

    def validate_production_configuration(self, *, service: str) -> None:
        """Fail a production service startup for missing or insecure configuration."""
        from urllib.parse import urlsplit

        required = {
            "DOCDRIFT_GITHUB_APP_ID": self.github_app_id,
            "DOCDRIFT_GITHUB_APP_PRIVATE_KEY or DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH": self.github_app_private_key,
            "DOCDRIFT_DATABASE_URL": self.database_url,
            "DOCDRIFT_REDIS_URL": self.redis_url,
        }
        if service == "api":
            required.update(
                {
                    "DOCDRIFT_GITHUB_APP_SLUG": self.github_app_slug,
                    "DOCDRIFT_GITHUB_WEBHOOK_SECRET": self.github_webhook_secret,
                    "DOCDRIFT_GITHUB_OAUTH_CLIENT_ID": self.github_oauth_client_id,
                    "DOCDRIFT_GITHUB_OAUTH_CLIENT_SECRET": self.github_oauth_client_secret,
                    "DOCDRIFT_SESSION_ENCRYPTION_KEY": self.dashboard_session_encryption_key,
                }
            )
        elif service != "worker":
            raise ValueError("Production configuration validation requires service 'api' or 'worker'.")
        missing = sorted(name for name, value in required.items() if not value)
        if missing:
            raise ValueError("Production configuration is missing: " + ", ".join(missing) + ".")
        if self.github_app_id is None or not re.fullmatch(r"[0-9]+", self.github_app_id):
            raise ValueError("DOCDRIFT_GITHUB_APP_ID must contain only decimal digits in production.")
        try:
            private_key = serialization.load_pem_private_key(
                (self.github_app_private_key or "").encode("utf-8"), password=None
            )
        except (TypeError, ValueError):
            raise ValueError("DOCDRIFT_GITHUB_APP_PRIVATE_KEY must be a valid unencrypted PEM key in production.") from None
        if not isinstance(private_key, RSAPrivateKey):
            raise TypeError("DOCDRIFT_GITHUB_APP_PRIVATE_KEY must contain an RSA key in production.")
        database_url = urlsplit(self.database_url or "")
        database_host = database_url.hostname or ""
        if database_url.scheme not in {"postgres", "postgresql", "postgresql+asyncpg"} or not database_host:
            raise ValueError("Production DOCDRIFT_DATABASE_URL must be a PostgreSQL URL with a hostname.")
        private_database_host = database_host in {"localhost", "127.0.0.1", "::1", "postgres"} or database_host.endswith(".railway.internal")
        database_ssl_modes = parse_qs(database_url.query).get("sslmode", [])
        if not private_database_host and not (
            len(database_ssl_modes) == 1
            and database_ssl_modes[0] in {"verify-ca", "verify-full"}
        ):
            raise ValueError(
                "Production DOCDRIFT_DATABASE_URL must verify PostgreSQL TLS with sslmode=verify-ca or verify-full."
            )
        redis_url = urlsplit(self.redis_url or "")
        redis_host = redis_url.hostname or ""
        if redis_url.scheme not in {"redis", "rediss", "valkeys"} or not redis_host:
            raise ValueError("Production DOCDRIFT_REDIS_URL must be a Redis or TLS Valkey URL with a hostname.")
        private_redis_host = redis_host in {"localhost", "127.0.0.1", "::1", "redis"} or redis_host.endswith(".railway.internal")
        if redis_url.scheme not in {"rediss", "valkeys"} and not private_redis_host:
            raise ValueError("Production DOCDRIFT_REDIS_URL must use rediss:// or valkeys:// outside a private service network.")
        if service == "api":
            redirect = urlsplit(self.dashboard_oauth_redirect_uri)
            dashboard_origin = urlsplit(self.dashboard_origin)
            if dashboard_origin.scheme != "https" or redirect.scheme != "https":
                raise ValueError("Production dashboard origin and OAuth redirect URI must use HTTPS.")
            if redirect.netloc != dashboard_origin.netloc or not redirect.path.endswith("/auth/github/callback"):
                raise ValueError("Production OAuth callback must use the dashboard origin and GitHub callback path.")
            if not self.dashboard_cookie_secure:
                raise ValueError("DOCDRIFT_DASHBOARD_COOKIE_SECURE must be true in production.")
            if self.github_webhook_secret is None or len(self.github_webhook_secret) < 32:
                raise ValueError("DOCDRIFT_GITHUB_WEBHOOK_SECRET must contain at least 32 characters in production.")
            try:
                Fernet((self.dashboard_session_encryption_key or "").encode("utf-8"))
            except (TypeError, ValueError):
                raise ValueError("DOCDRIFT_SESSION_ENCRYPTION_KEY must be a valid Fernet key in production.") from None

    @classmethod
    def from_env(cls) -> Settings:
        """Build settings from supported environment variables."""
        environment = os.getenv("DOCDRIFT_ENVIRONMENT", "development").strip().lower()
        webhook_secret = os.getenv("DOCDRIFT_GITHUB_WEBHOOK_SECRET")
        app_id = os.getenv("DOCDRIFT_GITHUB_APP_ID")
        app_slug = os.getenv("DOCDRIFT_GITHUB_APP_SLUG")
        app_private_key = _github_app_private_key_from_env()
        database_url = os.getenv("DOCDRIFT_DATABASE_URL")
        if database_url and environment == "production":
            database_url = normalize_production_database_url(database_url.strip())
        redis_url = os.getenv("DOCDRIFT_REDIS_URL")
        llm_enabled = os.getenv("DOCDRIFT_LLM_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
        llm_provider = os.getenv("DOCDRIFT_LLM_PROVIDER", "anthropic").strip().lower()
        api_key = os.getenv("ANTHROPIC_API_KEY")
        try:
            timeout = float(os.getenv("DOCDRIFT_LLM_TIMEOUT_SECONDS", "20"))
            token_budget = int(os.getenv("DOCDRIFT_LLM_RUN_TOKEN_BUDGET", "20000"))
        except ValueError as error:
            raise ValueError("LLM timeout and run token budget must be numeric.") from error
        if not 0 < timeout <= 60 or not 1 <= token_budget <= MAX_LLM_RUN_TOKEN_BUDGET:
            raise ValueError("LLM timeout or run token budget is outside its supported bounds.")
        return cls(
            title=os.getenv("DOCDRIFT_API_TITLE", DEFAULT_TITLE).strip() or DEFAULT_TITLE,
            version=os.getenv("DOCDRIFT_API_VERSION", DEFAULT_VERSION).strip() or DEFAULT_VERSION,
            environment=environment,
            github_webhook_secret=webhook_secret
            if webhook_secret and webhook_secret.strip()
            else None,
            github_app_id=app_id.strip() if app_id and app_id.strip() else None,
            github_app_slug=app_slug.strip() if app_slug and app_slug.strip() else None,
            github_app_private_key=app_private_key,
            database_url=database_url.strip() if database_url and database_url.strip() else None,
            redis_url=redis_url.strip() if redis_url and redis_url.strip() else None,
            llm_enabled=llm_enabled,
            llm_provider=llm_provider,
            anthropic_api_key=api_key.strip() if api_key and api_key.strip() else None,
            anthropic_verification_model=os.getenv("DOCDRIFT_ANTHROPIC_VERIFICATION_MODEL", "").strip(),
            anthropic_fix_model=os.getenv("DOCDRIFT_ANTHROPIC_FIX_MODEL", "").strip(),
            llm_timeout_seconds=timeout,
            llm_run_token_budget=token_budget,
            ollama_base_url=os.getenv("DOCDRIFT_OLLAMA_BASE_URL", "http://localhost:11434").strip().rstrip("/"),
            ollama_model=os.getenv("DOCDRIFT_OLLAMA_MODEL", "").strip(),
            github_oauth_client_id=(os.getenv("DOCDRIFT_GITHUB_OAUTH_CLIENT_ID") or "").strip() or None,
            github_oauth_client_secret=(os.getenv("DOCDRIFT_GITHUB_OAUTH_CLIENT_SECRET") or "").strip() or None,
            dashboard_session_encryption_key=(os.getenv("DOCDRIFT_SESSION_ENCRYPTION_KEY") or "").strip() or None,
            dashboard_oauth_redirect_uri=(
                os.getenv("DOCDRIFT_GITHUB_OAUTH_REDIRECT_URI", "http://localhost:8000/auth/github/callback").strip()
            ),
            dashboard_origin=os.getenv("DOCDRIFT_DASHBOARD_ORIGIN", "http://localhost:5173").strip().rstrip("/"),
            dashboard_cookie_secure=os.getenv("DOCDRIFT_DASHBOARD_COOKIE_SECURE", "true").strip().lower()
            not in {"0", "false", "no"},
        )
