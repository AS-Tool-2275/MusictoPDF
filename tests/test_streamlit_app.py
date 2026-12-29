"""Streamlit entry-point smoke tests.

These tests verify that the user-facing shell can boot in CI. They do not
claim that Streamlit Community Cloud is deployed or that music recognition
is production-ready.
"""
from __future__ import annotations

import unittest

from streamlit.testing.v1 import AppTest


class StreamlitAppSmokeTests(unittest.TestCase):
    def test_app_renders_without_streamlit_exceptions(self) -> None:
        app = AppTest.from_file("app.py", default_timeout=30).run()

        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.title[0].value, "ScoreFlow")
        self.assertGreaterEqual(len(app.file_uploader), 1)
        # The analysis button is intentionally conditional on a file upload.
        # The initial smoke test verifies the upload entry point and app shell.
        self.assertTrue(any("Music recognition" in item.value for item in app.sidebar))
        self.assertTrue(any("Flag Lab" in heading.value for heading in app.header))


if __name__ == "__main__":
    unittest.main()
