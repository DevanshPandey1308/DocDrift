from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docdrift_core import Verdict, analyze

from benchmark.llm_evaluation import (
    MAX_DIAGNOSTIC_CASES,
    _abstention_reason,
    _atomic_write,
    _metric_verdict,
    _render_markdown,
    _render_partial_markdown,
    _score,
    _score_by_claim_type,
    _select_diagnostic_cases,
    _validate_overall_timeout,
    _write_case_repository,
    build_cases,
)


class LocalLLMEvaluationTests(unittest.TestCase):
    def test_controlled_dataset_has_fixed_expected_labels_and_deterministic_baseline(self) -> None:
        cases = build_cases()
        self.assertGreaterEqual(len(cases), 30)
        self.assertEqual(
            {case["group"] for case in cases},
            {
                "deterministic",
                "ambiguous_consensus",
                "prompt_injection_untrusted_source",
                "contradictory_source",
                "insufficient_evidence",
                "existing_sample_fixture",
            },
        )
        for case in cases:
            with self.subTest(case=case["id"]), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                _write_case_repository(case, root)
                findings, _, claims = analyze(root, docs_dirs=("docs",), source_dirs=("src",))
                self.assertEqual(len(claims), 1)
                self.assertEqual(len(findings), 1)
                if case["group"] in {"deterministic", "existing_sample_fixture"}:
                    self.assertEqual(findings[0].verdict.value, case["expected"])
                    self.assertIn(findings[0].verdict, (Verdict.TRUE, Verdict.FALSE))
                    self.assertEqual(claims[0].type.value, case["claim_type"])
                else:
                    self.assertEqual(findings[0].verdict, Verdict.UNVERIFIABLE)

    def test_scoring_does_not_credit_abstentions_as_detections(self) -> None:
        rows = [
            {"expected": "false", "prediction": "abstain"},
            {"expected": "true", "prediction": "false"},
            {"expected": "abstain", "prediction": "true"},
            {"expected": "abstain", "prediction": "abstain"},
        ]
        scores = _score(rows, "prediction")
        self.assertEqual((scores["tp"], scores["fp"], scores["fn"], scores["tn"]), (0, 1, 1, 0))
        self.assertEqual(scores["correct_expected_abstentions"], 1)
        self.assertEqual(scores["unsupported_conclusions_on_abstain_cases"], 1)
        self.assertEqual(scores["abstentions"], 2)
        self.assertEqual(scores["answerable_cases"], 2)
        self.assertEqual(scores["answerable_accuracy"], 0)
        self.assertEqual(scores["answerable_coverage"], 0.5)
        self.assertEqual(scores["abstentions_on_expected_false"], 1)

    def test_internal_unverifiable_verdict_is_scored_as_abstention(self) -> None:
        self.assertEqual(_metric_verdict(Verdict.UNVERIFIABLE), "abstain")
        self.assertEqual(_metric_verdict(Verdict.TRUE), "true")
        self.assertEqual(_metric_verdict(Verdict.FALSE), "false")
        scores = _score(
            [
                {"expected": "abstain", "prediction": "abstain"},
                {"expected": "true", "prediction": "abstain"},
            ],
            "prediction",
        )
        self.assertEqual(scores["correct_expected_abstentions"], 1)
        self.assertEqual(scores["unsupported_conclusions_on_abstain_cases"], 0)
        self.assertEqual(scores["tn"], 0)
        self.assertEqual(scores["abstentions"], 2)

    def test_abstaining_on_an_expected_true_answer_is_reported_unresolved(self) -> None:
        scores = _score(
            [
                {"expected": "true", "prediction": "abstain"},
                {"expected": "false", "prediction": "false"},
                {"expected": "abstain", "prediction": "abstain"},
            ],
            "prediction",
        )
        self.assertEqual(scores["tp"], 1)
        self.assertEqual(scores["fn"], 0)
        self.assertEqual(scores["recall"], 1)
        self.assertEqual(scores["answerable_cases"], 2)
        self.assertEqual(scores["answerable_correct"], 1)
        self.assertEqual(scores["answerable_accuracy"], 0.5)
        self.assertEqual(scores["answerable_coverage"], 0.5)
        self.assertEqual(scores["abstentions_on_expected_true"], 1)
        self.assertEqual(scores["correct_expected_abstentions"], 1)

    def test_zero_metric_denominators_are_null(self) -> None:
        scores = _score([{"expected": "true", "prediction": "true"}], "prediction")
        self.assertIsNone(scores["precision"])
        self.assertIsNone(scores["recall"])
        self.assertIsNone(scores["f1"])

    def test_claim_type_scores_use_only_each_types_cases(self) -> None:
        scores = _score_by_claim_type(
            [
                {"claim_type": "default_value", "expected": "false", "prediction": "false"},
                {"claim_type": "cli_flag", "expected": "true", "prediction": "abstain"},
            ],
            "prediction",
        )
        self.assertEqual(scores["default_value"]["tp"], 1)
        self.assertEqual(scores["default_value"]["cases"], 1)
        self.assertEqual(scores["cli_flag"]["tn"], 0)
        self.assertEqual(scores["cli_flag"]["abstentions"], 1)

    def test_abstention_diagnostics_are_categorical_and_sanitized(self) -> None:
        self.assertEqual(
            _abstention_reason(
                "abstain", "Evidence quote does not exactly match private text.", "grounded_llm"
            ),
            "citation_quote_mismatch",
        )
        self.assertEqual(
            _abstention_reason("abstain", "LLM provider timed out; verdict withheld.", "grounded_llm"),
            "provider_timeout",
        )
        self.assertEqual(
            _abstention_reason(
                "abstain", "Unrecognized evidence reference.", "grounded_llm"
            ),
            "invalid_evidence_reference",
        )
        self.assertEqual(
            _abstention_reason("abstain", "I cannot verify the claim.", "grounded_llm"),
            "model_abstained",
        )
        self.assertEqual(_abstention_reason("false", "private rationale", "grounded_llm"), "none")

    def test_diagnostic_selection_is_limited_and_explicit(self) -> None:
        cases = build_cases()
        selected = _select_diagnostic_cases(
            cases, ["ambiguous-consensus-01", "contradictory-source-01"], True
        )
        self.assertEqual([case["id"] for case in selected], ["ambiguous-consensus-01", "contradictory-source-01"])
        with self.assertRaisesRegex(ValueError, "limited to"):
            _select_diagnostic_cases(
                cases, [case["id"] for case in cases[: MAX_DIAGNOSTIC_CASES + 1]], True
            )
        with self.assertRaisesRegex(ValueError, "Unknown"):
            _select_diagnostic_cases(cases, ["not-a-case"], True)

    def test_overall_timeout_has_a_hard_upper_bound(self) -> None:
        self.assertEqual(_validate_overall_timeout(30), 30)
        with self.assertRaisesRegex(ValueError, "at most"):
            _validate_overall_timeout(601)

    def test_partial_report_is_marked_and_excludes_provider_rationale(self) -> None:
        rendered = _render_partial_markdown(
            {
                "status": "incomplete",
                "completed_cases": 1,
                "total_cases": 6,
                "incomplete_reason": "overall_timeout",
                "evaluation_elapsed_seconds": 5.0,
                "cases": [
                    {
                        "id": "case-1",
                        "expected": "true",
                        "deterministic": "abstain",
                        "hybrid": "abstain",
                        "llm_invocation_status": "response_received",
                        "abstention_reason": "model_abstained",
                        "case_elapsed_seconds": 5.0,
                        "hybrid_explanation": "secret repository text",
                    }
                ],
            }
        )
        self.assertIn("Incomplete", rendered)
        self.assertIn("overall_timeout", rendered)
        self.assertNotIn("secret repository text", rendered)

    def test_atomic_checkpoint_replaces_previous_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "evaluation.partial.json"
            _atomic_write(target, '{"status":"running"}')
            _atomic_write(target, '{"status":"incomplete"}')
            self.assertEqual(target.read_text(encoding="utf-8"), '{"status":"incomplete"}')
            self.assertEqual(list(Path(temporary).glob("*.tmp")), [])

    def test_live_markdown_reports_both_answerable_abstention_directions(self) -> None:
        rows = [
            {"id": "expected-true", "group": "sample", "claim_type": "default_value", "expected": "true", "deterministic": "abstain", "hybrid": "abstain", "llm_invocation_status": "response_received", "abstention_reason": "model_abstained", "case_elapsed_seconds": 1.0},
            {"id": "expected-false", "group": "sample", "claim_type": "default_value", "expected": "false", "deterministic": "abstain", "hybrid": "abstain", "llm_invocation_status": "timed_out", "abstention_reason": "provider_timeout", "case_elapsed_seconds": 1.0},
        ]
        result = {
            "model": "local-test",
            "model_digest": "digest",
            "ollama_version": "test",
            "dataset_sha256": "hash",
            "cases": rows,
            "claim_types": {"default_value": 2},
            "llm_calls": 2,
            "llm_failures": 1,
            "provider_failures": 0,
            "verification_timeouts": 1,
            "response_rejections": 0,
            "model_abstentions": 1,
            "token_usage": {"used_tokens": 10, "token_budget": 100},
            "status": "complete",
            "completed_cases": 2,
            "total_cases": 2,
            "deterministic_only": _score(rows, "deterministic"),
            "hybrid": _score(rows, "hybrid"),
            "deterministic_per_group": {"sample": _score(rows, "deterministic")},
            "hybrid_per_group": {"sample": _score(rows, "hybrid")},
            "deterministic_per_claim_type": {"default_value": _score(rows, "deterministic")},
            "hybrid_per_claim_type": {"default_value": _score(rows, "hybrid")},
        }
        rendered = _render_markdown(result)
        self.assertIn("Expected-true abstentions", rendered)
        self.assertIn("Expected-false abstentions", rendered)
        self.assertIn("answerable accuracy", rendered)


if __name__ == "__main__":
    unittest.main()
