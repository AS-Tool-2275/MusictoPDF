from __future__ import annotations

import io
import unittest
import zipfile

from scoreflow.output_package import build_output_package


class OutputPackagePathTests(unittest.TestCase):
    def test_windows_and_parent_paths_are_reduced_to_safe_basenames(self):
        payload, manifest = build_output_package([
            {"file_name": r"C:\\users\\ray\\deliverables\\final.pdf", "data": b"%PDF-test"},
            {"file_name": "../reports/qa.json", "data": b"{}"},
        ])
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertIn("final.pdf", archive.namelist())
            self.assertIn("qa.json", archive.namelist())
            self.assertNotIn("C:", " ".join(archive.namelist()))
            self.assertTrue(all("/../" not in name for name in archive.namelist()))


if __name__ == "__main__":
    unittest.main()
