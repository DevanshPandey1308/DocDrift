from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docdrift_core import Verdict, analyze

from benchmark.llm_evaluation import (
    _metric_verdict,
    _score,
    _score_by_claim_type,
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


if __name__ == "__main__":
    unittest.main()
