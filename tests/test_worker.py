from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self
from unittest.mock import AsyncMock, patch

from arq.connections import RedisSettings
from arq.worker import Retry
from docdrift_api.config import Settings
from docdrift_api.models import RunStatus
from docdrift_worker import worker
from docdrift_worker.fix_integration import DeterministicDefaultFixCandidateClient
from docdrift_worker.github import GitHubPublicationError
from docdrift_worker.llm_provider import OllamaDocDriftProvider


class FakeTransaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_: object) -> None:
        return None


class WorkerImportTests(unittest.TestCase):
    def test_production_worker_import_does_not_validate_api_only_settings(self) -> None:
        root = Path(__file__).resolve().parents[1]
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("DOCDRIFT_") and key not in {"DATABASE_URL", "REDIS_URL"}
        }
        source_paths = [
            root / "apps/api/src",
            root / "apps/worker/src",
            root / "packages/core/src",
            root / "packages/cli/src",
            root / "apps/mcp/src",
        ]
        environment["PYTHONPATH"] = os.pathsep.join(map(str, source_paths))
        environment["DOCDRIFT_ENVIRONMENT"] = "production"
        result = subprocess.run(
            [sys.executable, "-c", "import docdrift_worker.worker"],
            cwd=root,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Production configuration is missing", result.stderr)


class FakeSession:
    def __init__(self, run: SimpleNamespace | None) -> None:
        self.run = run
        self.findings: list[object] = []
        self.flush_count = 0
        self.fail_flush_at: int | None = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> FakeTransaction:
        return FakeTransaction()

    async def scalar(self, _: object) -> SimpleNamespace | None:
        return self.run

    async def flush(self) -> None:
        self.flush_count += 1
        if self.flush_count == self.fail_flush_at:
            raise OSError("temporary database outage")

    async def execute(self, _: object) -> None:
        return None


class FakeSessionFactory:
    def __init__(self, run: SimpleNamespace | None) -> None:
        self.session = FakeSession(run)

    def __call__(self) -> FakeSession:
        return self.session


def make_run(status: RunStatus = RunStatus.PENDING) -> SimpleNamespace:
    return SimpleNamespace(
        id=5,
        repository_id=3,
        repository=SimpleNamespace(full_name="owner/project"),
        pull_request_number=10,
        head_sha="a" * 40,
        status=status,
    )


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def run_without_event_loop(coroutine: Any) -> Any:
        try:
            coroutine.send(None)
        except StopIteration as completed:
            return completed.value
        raise AssertionError("worker test coroutine unexpectedly suspended")

    def test_worker_requires_explicit_redis_and_database_configuration(self) -> None:
        with self.assertRaisesRegex(ValueError, "DOCDRIFT_REDIS_URL"):
            worker.create_worker(Settings(database_url="postgresql://db/docdrift"))
        with self.assertRaisesRegex(ValueError, "DOCDRIFT_DATABASE_URL"):
            worker.create_worker(Settings(redis_url="redis://redis:6379/0"))

    def test_worker_uses_explicit_redis_settings_and_bounded_defaults(self) -> None:
        instance = worker.create_worker(
            Settings(
                database_url="postgresql://db/docdrift",
                redis_url="redis://user:password@redis:6379/3",
            )
        )

        self.assertIsInstance(instance.redis_settings, RedisSettings)
        assert instance.redis_settings is not None
        self.assertEqual(instance.redis_settings.host, "redis")
        self.assertEqual(instance.redis_settings.database, 3)
        self.assertEqual(instance.max_tries, worker.MAX_JOB_TRIES)
        self.assertEqual(instance.job_timeout_s, worker.JOB_TIMEOUT_SECONDS)

    def test_worker_accepts_optional_fix_and_verification_clients(self) -> None:
        candidate_client = object()
        verification_client = object()
        with patch.object(worker, "Worker") as worker_type:
            worker.create_worker(
                Settings(
                    database_url="postgresql://db/docdrift",
                    redis_url="redis://redis:6379/0",
                ),
                fix_candidate_client=candidate_client,  # type: ignore[arg-type]
                verification_client=verification_client,  # type: ignore[arg-type]
            )

        context = worker_type.call_args.kwargs["ctx"]
        self.assertIs(context["fix_candidate_client"], candidate_client)
        self.assertIs(context["verification_client"], verification_client)

    async def test_worker_selects_ollama_only_when_explicitly_configured(self) -> None:
        with patch.object(worker, "Worker") as worker_type:
            worker.create_worker(
                Settings(
                    database_url="postgresql://db/docdrift",
                    redis_url="redis://redis:6379/0",
                    llm_enabled=True,
                    llm_provider="ollama",
                    ollama_base_url="http://host.docker.internal:11434",
                    ollama_model="llama3.2:1b",
                )
            )

        context = worker_type.call_args.kwargs["ctx"]
        provider = context["llm_provider"]
        self.assertIsInstance(provider, OllamaDocDriftProvider)
        await worker.on_shutdown(context)

    def test_ollama_configuration_never_falls_back_to_anthropic(self) -> None:
        with patch.object(worker, "Worker") as worker_type:
            worker.create_worker(
                Settings(
                    database_url="postgresql://db/docdrift",
                    redis_url="redis://redis:6379/0",
                    llm_enabled=True,
                    llm_provider="ollama",
                    anthropic_api_key="synthetic-test-key",
                    anthropic_verification_model="verify",
                    anthropic_fix_model="fix",
                )
            )
        self.assertIsNone(worker_type.call_args.kwargs["ctx"]["llm_provider"])

    def test_process_run_forwards_opt_in_fix_clients_to_analysis_and_publication(self) -> None:
        factory = FakeSessionFactory(make_run())
        candidate_client = object()
        verification_client = object()
        with (
            patch.object(
                worker,
                "run_analysis_pipeline",
                new=AsyncMock(return_value=RunStatus.COMPLETED.value),
            ) as analyze,
            patch.object(
                worker,
                "publish_completed_run",
                new=AsyncMock(return_value="published"),
            ) as publish,
        ):
            result = self.run_without_event_loop(
                worker.process_run(
                    {
                        "session_factory": factory,
                        "fix_candidate_client": candidate_client,
                        "verification_client": verification_client,
                    },
                    5,
                )
            )

        self.assertEqual(result["publication"], "published")
        analyze.assert_awaited_once()
        analysis_options = analyze.call_args.kwargs
        self.assertIs(analysis_options["fix_candidate_client"], candidate_client)
        self.assertIs(analysis_options["verification_client"], verification_client)
        self.assertIsInstance(analysis_options["verified_fix_sink"], list)
        publish.assert_awaited_once()
        self.assertEqual(publish.call_args.kwargs["verified_fix_suggestions"], ())

    async def test_startup_and_shutdown_manage_database_engine(self) -> None:
        engine = object()
        factory = object()
        context: dict[str, Any] = {"database_url": "postgresql://db/docdrift"}
        with (
            patch.object(worker, "create_session_factory", return_value=(factory, engine)) as create,
            patch.object(worker, "dispose_engine", new=AsyncMock()) as dispose,
        ):
            await worker.on_startup(context)
            self.assertIs(context["session_factory"], factory)
            self.assertIs(context["database_engine"], engine)
            await worker.on_shutdown(context)

        create.assert_called_once_with("postgresql://db/docdrift")
        dispose.assert_awaited_once_with(engine)
        self.assertNotIn("session_factory", context)
        self.assertNotIn("database_engine", context)

    async def test_worker_reports_state_returned_by_analysis_pipeline(self) -> None:
        factory = FakeSessionFactory(make_run())
        with (
            patch.object(
                worker,
                "run_analysis_pipeline",
                new=AsyncMock(return_value=RunStatus.COMPLETED.value),
            ) as analyze,
            patch.object(
                worker, "publish_completed_run", new=AsyncMock(return_value="published")
            ) as publish,
        ):
            result = await worker.process_run({"session_factory": factory}, 5)

        self.assertEqual(
            result,
            {"run_id": 5, "state": RunStatus.COMPLETED.value, "publication": "published"},
        )
        analyze.assert_awaited_once()
        self.assertIsInstance(
            analyze.call_args.kwargs["fix_candidate_client"],
            DeterministicDefaultFixCandidateClient,
        )
        self.assertIsInstance(analyze.call_args.kwargs["verified_fix_sink"], list)
        publish.assert_awaited_once()

    async def test_process_run_skips_analysis_after_last_monitor_disconnects(self) -> None:
        factory = FakeSessionFactory(make_run())
        with (
            patch("docdrift_worker.worker.repository_is_monitored", new=AsyncMock(return_value=False)),
            patch("docdrift_worker.worker.run_analysis_pipeline", new=AsyncMock()) as analyze,
            patch("docdrift_worker.worker.publish_completed_run", new=AsyncMock()) as publish,
        ):
            result = await worker.process_run({"session_factory": factory}, 5)
        self.assertEqual(result, {"run_id": 5, "state": RunStatus.FAILED.value, "publication": "skipped"})
        analyze.assert_not_awaited()
        publish.assert_not_awaited()

    async def test_missing_run_is_a_safe_no_op(self) -> None:
        self.assertEqual(
            await worker.process_run({"session_factory": FakeSessionFactory(None)}, 999),  # type: ignore[arg-type]
            {"run_id": 999, "state": "missing", "publication": "not_attempted"},
        )

    async def test_terminal_state_is_not_reanalyzed_or_overwritten(self) -> None:
        for status in (RunStatus.COMPLETED, RunStatus.FAILED):
            with self.subTest(status=status):
                factory = FakeSessionFactory(make_run(status))
                with patch.object(
                    worker,
                    "publish_completed_run",
                    new=AsyncMock(return_value="failed"),
                ):
                    result = await worker.process_run({"session_factory": factory}, 5)
                self.assertEqual(
                    result,
                    {
                        "run_id": 5,
                        "state": status.value,
                        "publication": "failed"
                        if status == RunStatus.COMPLETED
                        else "not_attempted",
                    },
                )
                self.assertEqual(factory.session.run.status, status)

    async def test_transient_failure_retries_then_marks_active_run_failed(self) -> None:
        factory = FakeSessionFactory(make_run())
        controls = {5: object()}
        context = {"session_factory": factory, "job_try": 1, "llm_controls_by_run": controls}
        with (
            patch.object(worker, "run_analysis_pipeline", side_effect=OSError("source secret")),
            patch.object(worker, "_mark_failed_if_active", new=AsyncMock()) as mark_failed,
            self.assertRaises(Retry) as raised,
        ):
            await worker.process_run(context, 5)
        self.assertEqual(raised.exception.defer_score, 1000)
        mark_failed.assert_not_awaited()
        self.assertIn(5, controls, "retry must retain per-run controls for the next attempt")

        context["job_try"] = worker.MAX_JOB_TRIES
        with (
            patch.object(worker, "run_analysis_pipeline", side_effect=OSError("temporary")),
            patch.object(worker, "_mark_failed_if_active", new=AsyncMock()) as mark_failed,
            self.assertRaises(worker.RunProcessingError),
        ):
            await worker.process_run(context, 5)
        mark_failed.assert_awaited_once_with(factory, 5)
        self.assertNotIn(5, controls, "terminal runs must release per-run controls")

    async def test_nontransient_failure_marks_run_failed_without_retry(self) -> None:
        factory = FakeSessionFactory(make_run())
        controls = {5: object()}
        with (
            patch.object(worker, "run_analysis_pipeline", side_effect=ValueError("bad row")),
            patch.object(worker, "_mark_failed_if_active", new=AsyncMock()) as mark_failed,
            self.assertRaises(worker.RunProcessingError),
        ):
            await worker.process_run(
                {"session_factory": factory, "llm_controls_by_run": controls}, 5
            )
        mark_failed.assert_awaited_once_with(factory, 5)
        self.assertEqual(controls, {})

    async def test_publication_retry_never_marks_successful_analysis_failed(self) -> None:
        run = make_run(RunStatus.COMPLETED)
        factory = FakeSessionFactory(run)
        with (
            patch.object(
                worker,
                "run_analysis_pipeline",
                new=AsyncMock(return_value=RunStatus.COMPLETED.value),
            ),
            patch.object(
                worker,
                "publish_completed_run",
                side_effect=GitHubPublicationError(
                    "GitHub unavailable", transient=True, retry_after_seconds=42
                ),
            ),
            patch.object(worker, "_mark_failed_if_active", new=AsyncMock()) as mark_failed,
            self.assertRaises(Retry) as raised,
        ):
            await worker.process_run({"session_factory": factory, "job_try": 1}, 5)
        self.assertEqual(raised.exception.defer_score, 42_000)
        mark_failed.assert_not_awaited()
        self.assertEqual(run.status, RunStatus.COMPLETED)

    async def test_permanent_publication_failure_returns_completed_analysis(self) -> None:
        run = make_run(RunStatus.COMPLETED)
        factory = FakeSessionFactory(run)
        persisted_findings = [object()]
        factory.session.findings = persisted_findings
        with (
            patch.object(
                worker,
                "run_analysis_pipeline",
                new=AsyncMock(return_value=RunStatus.COMPLETED.value),
            ),
            patch.object(
                worker,
                "publish_completed_run",
                new=AsyncMock(return_value="failed"),
            ) as publish,
        ):
            result = await worker.process_run({"session_factory": factory}, 5)
        self.assertEqual(
            result,
            {"run_id": 5, "state": RunStatus.COMPLETED.value, "publication": "failed"},
        )
        self.assertEqual(run.status, RunStatus.COMPLETED)
        self.assertEqual(factory.session.findings, persisted_findings)
        publish.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
