"""Credential-safe GitHub App checkout for private pull-request revisions."""

from __future__ import annotations

import asyncio
import io
import re
import tarfile
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath

import httpx

from .checkout import RepositoryCheckoutError, parse_added_markdown_lines
from .github import GITHUB_API, GitHubAppCheckRunPublisher, GitHubPublicationError

_REPOSITORY_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_COMMIT_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
_MAX_EXPANDED_BYTES = 128 * 1024 * 1024
_MAX_ARCHIVE_FILES = 20_000
_MAX_DIFF_BYTES = 12 * 1024 * 1024


class GitHubInstallationRepositoryCheckout:
    """Download and safely unpack one pinned revision without passing credentials to Git."""

    def __init__(
        self,
        app_id: str | None,
        private_key: str | None,
        *,
        timeout_seconds: float = 30.0,
        temporary_parent: Path | None = None,
        client_factory: Callable[..., httpx.AsyncClient] = httpx.AsyncClient,
        token_factory: Callable[[httpx.AsyncClient, int, int], Awaitable[str]] | None = None,
    ) -> None:
        if not 0 < timeout_seconds <= 60:
            raise ValueError("Private checkout timeout must be greater than zero and at most 60 seconds.")
        self._tokens = GitHubAppCheckRunPublisher(app_id, private_key, client_factory=client_factory)
        self.timeout_seconds = timeout_seconds
        self.temporary_parent = temporary_parent
        self.client_factory = client_factory
        self.token_factory = token_factory
        self._markdown_diffs: dict[Path, dict[str, frozenset[int]] | None] = {}

    @staticmethod
    def _repo_path(full_name: str) -> str:
        if not isinstance(full_name, str) or full_name.count("/") != 1:
            raise RepositoryCheckoutError("Repository identity is invalid.")
        owner, name = full_name.split("/", 1)
        if not _REPOSITORY_COMPONENT.fullmatch(owner) or not _REPOSITORY_COMPONENT.fullmatch(name):
            raise RepositoryCheckoutError("Repository identity is invalid.")
        return f"/repos/{owner}/{name}"

    async def _read_bounded(self, response: httpx.Response, maximum: int) -> bytes:
        chunks: list[bytes] = []
        length = 0
        async for chunk in response.aiter_bytes():
            length += len(chunk)
            if length > maximum:
                raise RepositoryCheckoutError("GitHub returned an oversized repository archive.")
            chunks.append(chunk)
        return b"".join(chunks)

    async def _archive(
        self, client: httpx.AsyncClient, repository_path: str, head_sha: str, token: str
    ) -> bytes:
        async with client.stream(
            "GET",
            f"{repository_path}/tarball/{head_sha.lower()}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        ) as response:
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location", "")
                parsed = httpx.URL(location)
                if (
                    parsed.scheme != "https"
                    or parsed.host != "codeload.github.com"
                    or parsed.username
                    or parsed.port not in {None, 443}
                ):
                    raise RepositoryCheckoutError("GitHub returned an unsafe archive location.")
                archive_url = location
            elif response.status_code == 200:
                archive = await self._read_bounded(response, _MAX_ARCHIVE_BYTES)
                if not archive:
                    raise RepositoryCheckoutError("GitHub returned an empty repository archive.")
                return archive
            else:
                raise RepositoryCheckoutError("GitHub denied access to the requested repository revision.")
        async with client.stream("GET", archive_url) as response:
            if response.status_code != 200:
                raise RepositoryCheckoutError("GitHub could not provide the requested repository revision.")
            archive = await self._read_bounded(response, _MAX_ARCHIVE_BYTES)
        if not archive:
            raise RepositoryCheckoutError("GitHub returned an empty repository archive.")
        return archive

    @staticmethod
    def _extract_archive(archive: bytes, destination: Path) -> None:
        expanded = 0
        count = 0
        root_prefix: str | None = None
        try:
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
                for member in bundle:
                    count += 1
                    if count > _MAX_ARCHIVE_FILES:
                        raise RepositoryCheckoutError("Repository archive contains too many entries.")
                    path = PurePosixPath(member.name)
                    if (
                        path.is_absolute()
                        or "\\" in member.name
                        or "\x00" in member.name
                        or ":" in member.name
                        or any(part in {"", ".", ".."} for part in path.parts)
                    ):
                        raise RepositoryCheckoutError("Repository archive contains an unsafe path.")
                    if root_prefix is None:
                        root_prefix = path.parts[0]
                    if path.parts[0] != root_prefix:
                        raise RepositoryCheckoutError("Repository archive has an invalid root directory.")
                    relative = PurePosixPath(*path.parts[1:])
                    if not relative.parts:
                        continue
                    if not member.isdir() and not member.isfile():
                        raise RepositoryCheckoutError("Repository archive contains a link or special file.")
                    target = destination.joinpath(*relative.parts)
                    if not target.resolve().is_relative_to(destination.resolve()):
                        raise RepositoryCheckoutError("Repository archive contains an unsafe path.")
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    if member.size < 0 or member.size > _MAX_EXPANDED_BYTES:
                        raise RepositoryCheckoutError("Repository archive contains an oversized file.")
                    expanded += member.size
                    if expanded > _MAX_EXPANDED_BYTES:
                        raise RepositoryCheckoutError("Repository archive expands beyond its size limit.")
                    source = bundle.extractfile(member)
                    if source is None:
                        raise RepositoryCheckoutError("Repository archive contains an unreadable file.")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as output:
                        remaining = member.size
                        while remaining:
                            chunk = source.read(min(64 * 1024, remaining))
                            if not chunk:
                                raise RepositoryCheckoutError("Repository archive was truncated.")
                            output.write(chunk)
                            remaining -= len(chunk)
        except (tarfile.TarError, OSError, ValueError):
            raise RepositoryCheckoutError("GitHub returned an invalid repository archive.") from None
        if root_prefix is None:
            raise RepositoryCheckoutError("GitHub returned an empty repository archive.")

    async def _diff(
        self,
        client: httpx.AsyncClient,
        repository_path: str,
        pull_request_number: int,
        token: str,
        head_sha: str,
        base_sha: str | None,
    ) -> dict[str, frozenset[int]] | None:
        try:
            async with client.stream(
                "GET",
                f"{repository_path}/pulls/{pull_request_number}",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            ) as response:
                if response.status_code != 200:
                    return None
                await response.aread()
                pull = response.json()
                if (
                    not isinstance(pull, dict)
                    or pull.get("state") != "open"
                    or not isinstance(pull.get("head"), dict)
                    or not isinstance(pull["head"].get("sha"), str)
                    or pull["head"]["sha"].lower() != head_sha.lower()
                    or (base_sha is not None and (
                        not isinstance(pull.get("base"), dict)
                        or not isinstance(pull["base"].get("sha"), str)
                        or pull["base"]["sha"].lower() != base_sha.lower()
                    ))
                ):
                    return None
            async with client.stream(
                "GET",
                f"{repository_path}/pulls/{pull_request_number}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github.v3.diff",
                },
            ) as response:
                if response.status_code != 200:
                    return None
                raw = await self._read_bounded(response, _MAX_DIFF_BYTES)
            return parse_added_markdown_lines(raw.decode("utf-8"))
        except (httpx.HTTPError, UnicodeError, RepositoryCheckoutError):
            return None

    @asynccontextmanager
    async def checkout(
        self,
        repository_full_name: str,
        pull_request_number: int,
        head_sha: str,
        base_sha: str | None = None,
        *,
        github_repository_id: int | None = None,
        installation_id: int | None = None,
    ) -> AsyncIterator[Path]:
        """Yield an in-memory-authorized, exact-SHA archive in a cleaned temporary folder."""
        repository_path = self._repo_path(repository_full_name)
        if (
            isinstance(pull_request_number, bool)
            or not isinstance(pull_request_number, int)
            or pull_request_number < 1
            or not isinstance(head_sha, str)
            or not _COMMIT_SHA.fullmatch(head_sha)
            or (base_sha is not None and (not isinstance(base_sha, str) or not _COMMIT_SHA.fullmatch(base_sha)))
            or isinstance(github_repository_id, bool)
            or not isinstance(github_repository_id, int)
            or github_repository_id < 1
            or isinstance(installation_id, bool)
            or not isinstance(installation_id, int)
            or installation_id < 1
        ):
            raise RepositoryCheckoutError("Persisted private repository revision is incomplete.")
        parent = self.temporary_parent.resolve() if self.temporary_parent is not None else None
        if parent is not None:
            parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="docdrift-private-", dir=parent) as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            try:
                async with self.client_factory(
                    base_url=GITHUB_API,
                    timeout=httpx.Timeout(self.timeout_seconds),
                    follow_redirects=False,
                    headers={"User-Agent": "DocDrift", "X-GitHub-Api-Version": "2022-11-28"},
                ) as client:
                    if self.token_factory is None:
                        token = await self._tokens.create_installation_token(
                            client,
                            installation_id,
                            github_repository_id,
                            permissions={"contents": "read", "pull_requests": "read"},
                        )
                    else:
                        token = await self.token_factory(client, installation_id, github_repository_id)
                    archive = await self._archive(client, repository_path, head_sha, token)
                    self._extract_archive(archive, root)
                    self._markdown_diffs[root] = await self._diff(
                        client, repository_path, pull_request_number, token, head_sha, base_sha
                    )
                    yield root
            except asyncio.CancelledError:
                raise
            except RepositoryCheckoutError:
                raise
            except GitHubPublicationError:
                raise RepositoryCheckoutError(
                    "GitHub App authorization for private repository analysis failed."
                ) from None
            except (httpx.HTTPError, TimeoutError, OSError):
                raise RepositoryCheckoutError("Private repository checkout failed safely.") from None
            finally:
                self._markdown_diffs.pop(root, None)

    async def changed_markdown_lines(
        self, repository_path: Path, base_sha: str | None, head_sha: str
    ) -> dict[str, frozenset[int]] | None:
        """Return exact added lines only when GitHub supplied a parseable PR diff."""
        if not _COMMIT_SHA.fullmatch(head_sha) or (base_sha is not None and not _COMMIT_SHA.fullmatch(base_sha)):
            return None
        return self._markdown_diffs.get(repository_path)

    async def changed_python_paths(
        self, repository_path: Path, base_sha: str | None, head_sha: str
    ) -> tuple[str, ...] | None:
        """Use full scans for private repositories until a complete impact map is available."""
        del repository_path, base_sha, head_sha
        return None
