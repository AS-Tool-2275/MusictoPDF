import io
import json
import unittest
import zipfile

from scoreflow_output_package import build_output_package


class ScoreFlowOutputPackageTests(unittest.TestCase):
    def _core_artifacts(self):
        return [
            {"file_name": "song.final.musicxml", "mime": "application/xml", "data": b"<score/>"},
            {"file_name": "song.final.pdf", "mime": "application/pdf", "data": b"%PDF-test"},
            {"file_name": "song.final.spacing_optimizer.json", "mime": "application/json", "data": b'{"status":"PASS"}'},
            {"file_name": "song.final.render_report.json", "mime": "application/json", "data": b'{"status":"PASS"}'},
        ]

    def test_builds_canonical_core_files_and_manifest(self):
        artifacts = self._core_artifacts() + [
            {"file_name": "song.lyrics_ocr.json", "mime": "application/json", "data": b'{"status":"REVIEW"}'},
        ]
        payload, manifest = build_output_package(
            artifacts,
            package_stem="song",
            quality_gates={"musicxml": True, "spacing": True, "render": True, "pdf_visual_qa": True},
        )

        self.assertEqual(manifest["status"], "RELEASE_READY")
        self.assertTrue(manifest["release_ready"])
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = set(archive.namelist())
            self.assertIn("song.musicxml", names)
            self.assertIn("song.pdf", names)
            self.assertIn("song.spacing_optimizer.json", names)
            self.assertIn("song.render_report.json", names)
            self.assertIn("reports/song.lyrics_ocr.json", names)
            saved_manifest = json.loads(archive.read("package_manifest.json"))
            self.assertEqual(saved_manifest, manifest)
            self.assertEqual(archive.read("song.musicxml"), b"<score/>")

        self.assertTrue(all(len(item["sha256"]) == 64 for item in manifest["artifacts"]))

    def test_accepts_multi_agent_stage_report_names_as_core_reports(self):
        artifacts = [
            {"file_name": "song.musicxml", "data": b"<score/>"},
            {"file_name": "song.pdf", "data": b"%PDF-test"},
            {"file_name": "layout.json", "mime": "application/json", "data": b'{"status":"PASS"}'},
            {"file_name": "render_pdf.json", "mime": "application/json", "data": b'{"status":"PASS"}'},
        ]
        payload, manifest = build_output_package(
            artifacts,
            package_stem="song",
            quality_gates={"pipeline": True, "validator": True},
        )
        self.assertEqual(manifest["status"], "RELEASE_READY")
        self.assertTrue(manifest["required_artifacts_present"]["spacing_optimizer"])
        self.assertTrue(manifest["required_artifacts_present"]["render_report"])
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertIn("song.spacing_optimizer.json", archive.namelist())
            self.assertIn("song.render_report.json", archive.namelist())

    def test_missing_core_artifact_is_incomplete_even_when_gates_pass(self):
        artifacts = [item for item in self._core_artifacts() if not item["file_name"].endswith(".pdf")]
        payload, manifest = build_output_package(
            artifacts,
            package_stem="song",
            quality_gates={"all_qa": True},
        )
        self.assertEqual(manifest["status"], "INCOMPLETE")
        self.assertFalse(manifest["release_ready"])
        self.assertFalse(manifest["required_artifacts_present"]["pdf"])
        self.assertTrue(any("Missing required deliverables: pdf" in item for item in manifest["blockers"]))

    def test_review_gate_keeps_complete_package_out_of_release_ready(self):
        payload, manifest = build_output_package(
            self._core_artifacts(),
            package_stem="song",
            quality_gates={"musicxml": True, "lyrics_ocr": False, "pdf_visual_qa": True},
        )
        self.assertEqual(manifest["status"], "PREVIEW_REVIEW")
        self.assertFalse(manifest["release_ready"])
        self.assertTrue(any("lyrics_ocr" in item for item in manifest["blockers"]))

    def test_empty_or_missing_gates_never_promote_package(self):
        _, manifest = build_output_package(self._core_artifacts(), package_stem="song")
        self.assertEqual(manifest["status"], "PREVIEW_REVIEW")
        self.assertFalse(manifest["release_ready"])

    def test_archive_paths_are_flattened_and_payload_types_are_checked(self):
        artifacts = self._core_artifacts() + [
            {"file_name": "../../unsafe/path.log", "data": "reviewed"},
        ]
        payload, manifest = build_output_package(
            artifacts,
            package_stem="song",
            quality_gates={"all": True},
        )
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertIn("reports/path.log", archive.namelist())
            self.assertFalse(any(name.startswith("/") or ".." in name.split("/") for name in archive.namelist()))

        with self.assertRaises(TypeError):
            build_output_package(
                [{"file_name": "broken.bin", "data": object()}],
                package_stem="song",
            )


if __name__ == "__main__":
    unittest.main()
