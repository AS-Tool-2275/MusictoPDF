"""Tests for the local HOMR benchmark report contract."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_homr_pdf.py"
_SPEC = importlib.util.spec_from_file_location("scoreflow_homr_benchmark", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_BENCHMARK = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BENCHMARK)


class HomrBenchmarkReportTests(unittest.TestCase):
    def make_artifact(self, candidates):
        return SimpleNamespace(
            producer_id="homr-cli:homr",
            candidates=tuple(candidates),
            measure_candidates=(),
            warnings=("approximate imgpos",),
            to_dict=lambda: {
                "source_sha256": "a" * 64,
                "candidate_count": len(candidates),
                "candidates": [],
                "warnings": ["approximate imgpos"],
            },
        )

    def test_report_explicitly_withholds_accuracy_without_human_ground_truth(self):
        source = SimpleNamespace(to_dict=lambda: {"source_sha256": "a" * 64, "page_count": 1})
        candidate = SimpleNamespace(status=SimpleNamespace(value="REVIEW"))
        report = _BENCHMARK.build_report(
            source,
            self.make_artifact([candidate]),
            elapsed_seconds=1.23456,
            timeout_seconds=900,
        )

        self.assertEqual(report["status"], "REVIEW_REQUIRED")
        self.assertEqual(report["accuracy"]["status"], "NOT_MEASURED_NO_HUMAN_GROUND_TRUTH")
        self.assertEqual(report["recognition"]["status_counts"], {"REVIEW": 1})
        self.assertTrue(report["safety"]["all_model_candidates_require_human_review"])
        self.assertFalse(report["safety"]["source_uploaded"])
        json.dumps(report)

    def test_empty_model_output_is_not_reported_as_recognition_accuracy(self):
        source = SimpleNamespace(to_dict=lambda: {"source_sha256": "b" * 64, "page_count": 1})
        report = _BENCHMARK.build_report(
            source,
            self.make_artifact([]),
            elapsed_seconds=0.5,
            timeout_seconds=900,
        )

        self.assertEqual(report["status"], "NO_SYMBOLS_RETURNED")
        self.assertEqual(report["recognition"]["candidate_count"], 0)
        self.assertEqual(report["accuracy"]["status"], "NOT_MEASURED_NO_HUMAN_GROUND_TRUTH")
        json.dumps(report)


if __name__ == "__main__":
    unittest.main()
