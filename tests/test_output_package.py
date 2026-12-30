"""Tests for traceable ScoreFlow output packaging."""
from __future__ import annotations

import io
import json
import unittest
import zipfile

from scoreflow.output_package import build_output_package


class OutputPackageTests(unittest.TestCase):
    def test_partial_package_is_review_and_manifest_hashes_match(self):
        payload, manifest = build_output_package([
            {"file_name": "../presentation.pdf", "data": b"%PDF-test", "role": "presentation"},
            {"file_name": "report.json", "data": "{\"status\":\"REVIEW\"}", "role": "qa"},
        ], package_stem="Choir score", quality_gates={"semantic_qa": False})
        self.assertEqual(manifest["status"], "PREVIEW_REVIEW")
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertEqual(archive.testzip(), None)
            self.assertIn("presentation.pdf", archive.namelist())
            saved = json.loads(archive.read("package_manifest.json"))
            self.assertEqual(saved["artifacts"][0]["path"], "presentation.pdf")
            self.assertEqual(len(saved["artifacts"][0]["sha256"]), 64)

    def test_missing_pdf_is_incomplete(self):
        payload, manifest = build_output_package([
            {"file_name": "notes.json", "data": b"{}"},
        ])
        self.assertEqual(manifest["status"], "INCOMPLETE")
        self.assertFalse(manifest["release_ready"])

    def test_release_ready_requires_pdf_and_explicit_all_pass_gates(self):
        _, manifest = build_output_package(
            [{"file_name": "final.pdf", "data": b"%PDF-test"}],
            quality_gates={"semantic_qa": True, "human_attestation": True},
        )
        self.assertEqual(manifest["status"], "RELEASE_READY")


if __name__ == "__main__":
    unittest.main()
