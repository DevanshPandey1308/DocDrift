from __future__ import annotations

import os
import subprocess
from pathlib import Path


def _git_environment() -> dict[str, str]:
    """Isolate fixture Git commands from inherited Git-specific environment."""
    environment = os.environ.copy()
    for key in tuple(environment):
        if key.upper().startswith("GIT_"):
            environment.pop(key, None)
    environment.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return environment


def run_git(*arguments: str) -> str:
    """Run a bounded local Git fixture command with isolated configuration."""
    result = subprocess.run(
        arguments,
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
        env=_git_environment(),
    )
    return result.stdout.strip()


def create_git_repository(path: Path, snapshots: tuple[dict[str, str], ...]) -> list[str]:
    """Create local commits with fixed identity for network-free Git tests."""
    path.mkdir(parents=True)
    run_git("git", "init", str(path))
    run_git("git", "-C", str(path), "config", "user.name", "DocDrift Tests")
    run_git("git", "-C", str(path), "config", "user.email", "docdrift-tests@example.invalid")
    revisions: list[str] = []
    for number, snapshot in enumerate(snapshots):
        for relative, contents in snapshot.items():
            target = path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(contents, encoding="utf-8")
        run_git("git", "-C", str(path), "add", "--all")
        run_git("git", "-C", str(path), "commit", "--quiet", "-m", f"snapshot {number}")
        revisions.append(run_git("git", "-C", str(path), "rev-parse", "HEAD"))
    return revisions
