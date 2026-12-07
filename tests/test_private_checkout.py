from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from docdrift_worker.checkout import RepositoryCheckoutError
from docdrift_worker.private_checkout import GitHubInstallationRepositoryCheckout

HEAD = "a" * 40
BASE = "b" * 40
TOKEN = "short-lived-test-token"


def archive_bytes() -> bytes:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        data = b"# Private test repository\n"
        info = tarfile.TarInfo("owner-repo-head/README.md")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return stream.getvalue()


def generated_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


class PrivateRepositoryCheckoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_checkout_scopes_token_and_checks_pinned_revision(self) -> None:
        archive = archive_bytes()
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            if request.url.path == "/app/installations/73/access_tokens":
                self.assertEqual(request.headers["authorization"].split()[0], "Bearer")
                self.assertEqual(
                    request.read(),
                    b'{"repository_ids":[58],"permissions":{"contents":"read","pull_requests":"read"}}',
                )
                return httpx.Response(201, json={"token": TOKEN})
            if request.url.path.endswith(f"/tarball/{HEAD}"):
                self.assertEqual(request.headers["authorization"], f"Bearer {TOKEN}")
                return httpx.Response(302, headers={"Location": "https://codeload.github.com/owner/repo/legacy.tar.gz/head"})
            if request.url.host == "codeload.github.com":
                self.assertNotIn("authorization", request.headers)
                return httpx.Response(200, content=archive)
            if request.url.path.endswith("/pulls/4") and request.headers.get("accept") == "application/vnd.github+json":
                return httpx.Response(200, json={"state": "open", "head": {"sha": HEAD}, "base": {"sha": BASE}})
            if request.url.path.endswith("/pulls/4"):
                return httpx.Response(200, text=(
                    "diff --git a/README.md b/README.md\n"
                    "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n"
                    "-Before\n+After\n"
                ))
            return httpx.Response(404)

        def factory(**kwargs: object) -> httpx.AsyncClient:
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

        with tempfile.TemporaryDirectory() as temporary:
            checkout = GitHubInstallationRepositoryCheckout(
                "12345", generated_key(), temporary_parent=Path(temporary), client_factory=factory
            )
            async with checkout.checkout(
                "owner/repo", 4, HEAD, base_sha=BASE,
                github_repository_id=58, installation_id=73,
            ) as root:
                self.assertEqual((root / "README.md").read_text(encoding="utf-8"), "# Private test repository\n")
                self.assertFalse((root / ".git" / "config").exists())
                self.assertEqual(await checkout.changed_markdown_lines(root, BASE, HEAD), {"README.md": frozenset({1})})
                self.assertIsNone(await checkout.changed_python_paths(root, BASE, HEAD))
                checkout_path = root
            self.assertFalse(checkout_path.exists())
            self.assertEqual(list(Path(temporary).iterdir()), [])

        self.assertTrue(all(TOKEN not in str(request.url) for request in seen))
        self.assertNotIn(TOKEN, repr(checkout._markdown_diffs))

    async def test_archive_symlink_is_rejected_and_temporary_data_is_removed(self) -> None:
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            link = tarfile.TarInfo("repo/link")
            link.type = tarfile.SYMTYPE
            link.linkname = "../../outside"
            archive.addfile(link)
        checkout = GitHubInstallationRepositoryCheckout("12345", generated_key())
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "repo"
            target.mkdir()
            with self.assertRaises(RepositoryCheckoutError):
                checkout._extract_archive(stream.getvalue(), target)
            self.assertEqual(list(target.iterdir()), [])

    async def test_missing_private_repository_identity_fails_before_network(self) -> None:
        checkout = GitHubInstallationRepositoryCheckout("12345", generated_key())
        with self.assertRaisesRegex(RepositoryCheckoutError, "revision is incomplete"):
            async with checkout.checkout(
                "owner/repo", 4, HEAD, github_repository_id=None, installation_id=73
            ):
                self.fail("invalid repository identity must not reach GitHub")

    async def test_expired_installation_authorization_is_sanitized_and_cleans_temp_files(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(401, json={"message": f"expired authorization {TOKEN}"})

        def factory(**kwargs: object) -> httpx.AsyncClient:
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

        with tempfile.TemporaryDirectory() as temporary:
            checkout = GitHubInstallationRepositoryCheckout(
                "12345", generated_key(), temporary_parent=Path(temporary), client_factory=factory
            )
            with self.assertRaises(RepositoryCheckoutError) as raised:
                async with checkout.checkout(
                    "owner/repo", 4, HEAD, github_repository_id=58, installation_id=73
                ):
                    self.fail("an expired App authorization must stop private checkout")
            self.assertNotIn(TOKEN, str(raised.exception))
            self.assertEqual(list(Path(temporary).iterdir()), [])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].url.path, "/app/installations/73/access_tokens")


if __name__ == "__main__":
    unittest.main()
