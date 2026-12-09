from __future__ import annotations

import json
import unittest
from collections.abc import Callable
from types import SimpleNamespace
from unittest.mock import patch

import docdrift_worker.llm_provider as llm_provider_module
import httpx
from docdrift_api.config import Settings
from docdrift_core import (
    Claim,
    ClaimType,
    Evidence,
    Finding,
    GroundedLLMClient,
    Verdict,
    VerificationRequest,
    VerificationSnippet,
)
from docdrift_core.verification import VerificationVerdict
from docdrift_worker.llm_provider import (
    AnthropicDocDriftProvider,
    OllamaDocDriftProvider,
    RunLLMControls,
)


class FakeMessages:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.text = ""

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.text)],
            usage=SimpleNamespace(input_tokens=12, output_tokens=5),
        )


class AnthropicAdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.messages = FakeMessages()
        self.provider = AnthropicDocDriftProvider(
            SimpleNamespace(messages=self.messages),
            verification_model="configured-verifier",
            fix_model="configured-fixer",
        )
        self.claim = Claim(
            "c1", ClaimType.DEFAULT, "timeout", {"value": "30"},
            "The timeout defaults to 30.", "docs/guide.md", 1, 0, 29,
        )
        self.snippet = VerificationSnippet("src/client.py", 2, "def connect(timeout=30): pass")
        self.request = VerificationRequest(self.claim, (self.snippet,))

    async def test_verification_uses_structured_output_and_reports_sdk_usage(self) -> None:
        self.messages.text = (
            '{"verdict":"true","evidence_refs":[{"ref":"'
            + self.snippet.reference
            + '","quote":"timeout=30"}],"rationale":"The source default matches."}'
        )
        controls = RunLLMControls(self.provider, token_budget=10_000)
        client = GroundedLLMClient(
            controls,
            evidence_sufficient=lambda claim, snippets, citations: True,
            timeout_seconds=1,
        )

        result = await client.verify(self.request)
        self.assertEqual(result.verdict, VerificationVerdict.TRUE)
        self.assertEqual((result.input_tokens, result.output_tokens), (12, 5))
        call = self.messages.calls[0]
        self.assertEqual(call["model"], "configured-verifier")
        self.assertEqual(call.get("tools", None), None)
        output_config = call["output_config"]
        self.assertIsInstance(output_config, dict)
        assert isinstance(output_config, dict)
        self.assertIn("format", output_config)

    async def test_cache_avoids_duplicates_and_invalidates_model_evidence_and_prompt(self) -> None:
        self.messages.text = "{}"
        controls = RunLLMControls(self.provider, token_budget=10_000)
        await controls.verify(self.request)
        await controls.verify(self.request)
        self.assertEqual(len(self.messages.calls), 1)
        self.assertEqual(controls.usage_record()["input_tokens"], 12)
        self.provider._verification_model = "new-model"
        await controls.verify(self.request)
        self.assertEqual(len(self.messages.calls), 2)
        changed_evidence = VerificationRequest(
            self.claim,
            (VerificationSnippet("src/client.py", 3, "def connect(timeout=31): pass"),),
        )
        await controls.verify(changed_evidence)
        self.assertEqual(len(self.messages.calls), 3)
        with patch.object(llm_provider_module, "VERIFY_SYSTEM_PROMPT", "new prompt version"):
            await controls.verify(changed_evidence)
        self.assertEqual(len(self.messages.calls), 4)

    async def test_fix_response_is_strict_and_carries_usage_without_applying_files(self) -> None:
        self.messages.text = '{"replacement":"The timeout defaults to 30."}'
        finding = Finding(
            self.claim,
            Verdict.FALSE,
            "Mismatch",
            (Evidence("src/client.py", 2, self.snippet.text),),
            "static_python",
        )
        controls = RunLLMControls(self.provider, token_budget=10_000)
        response = await controls.propose_replacement(finding, finding.evidence)
        self.assertIsNotNone(response)
        assert response is not None
        self.assertEqual(response.replacement, "The timeout defaults to 30.")
        self.assertEqual((response.input_tokens, response.output_tokens), (12, 5))
        self.assertEqual(controls.usage_record()["used_tokens"], 17)

        self.messages.text = '{"replacement":"ok","unexpected":"whole document"}'
        invalid = await self.provider.propose_replacement(finding, finding.evidence)
        self.assertIsNone(invalid)

    async def test_budget_exhaustion_fails_closed_through_grounded_client(self) -> None:
        self.messages.text = "{}"
        controls = RunLLMControls(self.provider, token_budget=1)
        client = GroundedLLMClient(
            controls,
            evidence_sufficient=lambda *_: True,
            timeout_seconds=1,
        )
        result = await client.verify(self.request)
        self.assertEqual(result.verdict, VerificationVerdict.ABSTAIN)
        self.assertEqual(self.messages.calls, [])


class OllamaAdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.claim = Claim(
            "c1", ClaimType.DEFAULT, "timeout", {"value": "30"},
            "The timeout defaults to 30.", "docs/guide.md", 1, 0, 29,
        )
        self.snippet = VerificationSnippet("src/client.py", 2, "def connect(timeout=30): pass")
        self.request = VerificationRequest(self.claim, (self.snippet,))
        self.calls: list[httpx.Request] = []

    def make_provider(
        self, handler: Callable[[httpx.Request], httpx.Response]
    ) -> tuple[OllamaDocDriftProvider, httpx.AsyncClient]:
        client = httpx.AsyncClient(
            base_url="http://ollama.test:11434",
            transport=httpx.MockTransport(handler),
        )
        return (
            OllamaDocDriftProvider(
                base_url="http://ollama.test:11434",
                model="llama3.2:1b",
                timeout_seconds=4,
                client=client,
            ),
            client,
        )

    async def test_verification_uses_schema_and_returns_actual_ollama_usage_fields(self) -> None:
        response_text = (
            '{"verdict":"true","evidence_refs":[{"ref":"'
            + self.snippet.reference
            + '","quote":"timeout=30"}],"rationale":"The cited declaration matches."}'
        )

        def respond(request: httpx.Request) -> httpx.Response:
            self.calls.append(request)
            body = json.loads(request.content)
            self.assertEqual(request.url.path, "/api/chat")
            self.assertEqual(body["model"], "llama3.2:1b")
            self.assertIs(body["stream"], False)
            self.assertEqual(body["options"], {"temperature": 0})
            self.assertIsInstance(body["format"], dict)
            return httpx.Response(
                200,
                json={
                    "message": {"content": response_text},
                    "prompt_eval_count": 42,
                    "eval_count": 9,
                },
            )

        provider, client = self.make_provider(respond)
        try:
            controls = RunLLMControls(provider, token_budget=10_000)
            grounded = GroundedLLMClient(
                controls,
                evidence_sufficient=lambda *_: True,
                timeout_seconds=4,
            )
            result = await grounded.verify(self.request)
            self.assertEqual(result.verdict, VerificationVerdict.TRUE)
            self.assertEqual((result.input_tokens, result.output_tokens), (42, 9))
        finally:
            await client.aclose()

    async def test_fix_response_is_strict_and_provider_errors_abstain(self) -> None:
        response_text = '{"replacement":"The timeout defaults to 30."}'

        def respond(request: httpx.Request) -> httpx.Response:
            self.calls.append(request)
            body = json.loads(request.content)
            content = response_text if body["format"]["required"] == ["replacement"] else "{}"
            return httpx.Response(
                200,
                json={"message": {"content": content}, "prompt_eval_count": 12, "eval_count": 5},
            )

        provider, client = self.make_provider(respond)
        try:
            finding = Finding(
                self.claim, Verdict.FALSE, "Mismatch", (Evidence("src/client.py", 2, self.snippet.text),),
                "static_python",
            )
            proposed = await provider.propose_replacement(finding, finding.evidence)
            self.assertIsNotNone(proposed)
            assert proposed is not None
            self.assertEqual(proposed.replacement, "The timeout defaults to 30.")
            self.assertEqual((proposed.input_tokens, proposed.output_tokens), (12, 5))

            response_text = '{"replacement":"text","extra":"whole document"}'
            self.assertIsNone(await provider.propose_replacement(finding, finding.evidence))
        finally:
            await client.aclose()

        def fail(_: httpx.Request) -> httpx.Response:
            return httpx.Response(503)

        failed_provider, failed_client = self.make_provider(fail)
        try:
            result = await GroundedLLMClient(
                failed_provider,
                evidence_sufficient=lambda *_: True,
                timeout_seconds=4,
            ).verify(self.request)
            self.assertEqual(result.verdict, VerificationVerdict.ABSTAIN)
        finally:
            await failed_client.aclose()

    async def test_fabricated_ollama_citation_abstains_and_cache_accounts_once(self) -> None:
        content = (
            '{"verdict":"true","evidence_refs":[{"ref":"ev_fabricated",'
            '"quote":"timeout=30"}],"rationale":"Unsupported claim."}'
        )

        def respond(request: httpx.Request) -> httpx.Response:
            self.calls.append(request)
            return httpx.Response(
                200,
                json={"message": {"content": content}, "prompt_eval_count": 20, "eval_count": 10},
            )

        provider, http_client = self.make_provider(respond)
        try:
            controls = RunLLMControls(provider, token_budget=10_000)
            grounded = GroundedLLMClient(
                controls, evidence_sufficient=lambda *_: True, timeout_seconds=4
            )
            first = await grounded.verify(self.request)
            second = await grounded.verify(self.request)
            self.assertEqual(first.verdict, VerificationVerdict.ABSTAIN)
            self.assertEqual(second.verdict, VerificationVerdict.ABSTAIN)
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(controls.calls, 1)
            self.assertEqual(controls.usage_record()["used_tokens"], 30)
        finally:
            await http_client.aclose()


class LLMSettingsTests(unittest.TestCase):
    def test_provider_is_disabled_without_explicit_configuration(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            settings = Settings.from_env()
        self.assertFalse(settings.llm_enabled)
        self.assertIsNone(settings.anthropic_api_key)

    def test_provider_settings_are_environment_backed_and_bounded(self) -> None:
        values = {
            "DOCDRIFT_LLM_ENABLED": "true",
            "ANTHROPIC_API_KEY": "example-secret",
            "DOCDRIFT_ANTHROPIC_VERIFICATION_MODEL": "verify-model",
            "DOCDRIFT_ANTHROPIC_FIX_MODEL": "fix-model",
            "DOCDRIFT_LLM_TIMEOUT_SECONDS": "12.5",
            "DOCDRIFT_LLM_RUN_TOKEN_BUDGET": "25000",
        }
        with patch.dict("os.environ", values, clear=True):
            settings = Settings.from_env()
        self.assertTrue(settings.llm_enabled)
        self.assertEqual(settings.anthropic_verification_model, "verify-model")
        self.assertEqual(settings.llm_timeout_seconds, 12.5)
        self.assertEqual(settings.llm_run_token_budget, 25_000)
        self.assertNotIn("example-secret", repr(settings))

        with self.assertRaises(ValueError):
            Settings(llm_run_token_budget=100_001)

    def test_ollama_is_explicit_and_validates_local_endpoint(self) -> None:
        values = {
            "DOCDRIFT_LLM_ENABLED": "true",
            "DOCDRIFT_LLM_PROVIDER": "ollama",
            "DOCDRIFT_OLLAMA_BASE_URL": "http://host.docker.internal:11434/",
            "DOCDRIFT_OLLAMA_MODEL": "llama3.2:1b",
        }
        with patch.dict("os.environ", values, clear=True):
            settings = Settings.from_env()
        self.assertTrue(settings.llm_enabled)
        self.assertEqual(settings.llm_provider, "ollama")
        self.assertEqual(settings.ollama_base_url, "http://host.docker.internal:11434")
        self.assertEqual(settings.ollama_model, "llama3.2:1b")
        with self.assertRaisesRegex(ValueError, "absolute HTTP"):
            Settings(llm_provider="ollama", ollama_base_url="http://user:pass@localhost:11434")
        with self.assertRaisesRegex(ValueError, "DOCDRIFT_LLM_PROVIDER"):
            Settings(llm_provider="unknown")

if __name__ == "__main__":
    unittest.main()
