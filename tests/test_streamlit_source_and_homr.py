"""Streamlit acceptance tests for source previews and HOMR readiness UX."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest


def make_png() -> bytes:
    image = Image.new("RGB", (500, 700), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class StreamlitSourceAndHomrTests(unittest.TestCase):
    def test_uv_isolated_cpu_backend_is_offered_when_homr_cli_is_missing(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"

        def find_executable(name: str):
            return {
                "homr": None,
                "uv": "/usr/local/bin/uv",
                "uvx": None,
            }.get(name)

        with patch(
            "scoreflow.recognition.homr_engine.shutil.which",
            side_effect=find_executable,
        ):
            app = AppTest.from_file(str(app_path), default_timeout=60).run()
            self.assertFalse(app.exception, msg=str(app.exception))
            app.file_uploader[0].set_value(("source.png", make_png(), "image/png"))
            app.run()
            app.button[0].click().run()
            self.assertFalse(app.exception, msg=str(app.exception))
            launcher_button = app.button(key="run_homr_backend")
            self.assertFalse(launcher_button.disabled)
            self.assertIn("CPU cô lập", launcher_button.label)
            self.assertTrue(
                any("HOMR CPU sẵn sàng qua launcher cô lập" in element.value
                    for element in app.success)
            )

    def test_source_preview_pdf_download_and_disabled_homr_when_cli_missing(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        with patch(
            "scoreflow.recognition.homr_engine.shutil.which",
            return_value=None,
        ):
            app = AppTest.from_file(str(app_path), default_timeout=60).run()
            self.assertFalse(app.exception, msg=str(app.exception))

            app.file_uploader[0].set_value(("source.png", make_png(), "image/png"))
            app.run()
            app.button[0].click().run()
            self.assertFalse(app.exception, msg=str(app.exception))

            homr_button = app.button(key="run_homr_backend")
            self.assertTrue(homr_button.disabled)
            self.assertTrue(
                any("Không tìm thấy HOMR hoặc uv launcher" in element.value for element in app.info)
            )
            self.assertTrue(
                any("Đã tạo PDF trình chiếu" in element.value for element in app.success)
            )
            self.assertGreater(len(app.get("download_button")), 0)


if __name__ == "__main__":
    unittest.main()
