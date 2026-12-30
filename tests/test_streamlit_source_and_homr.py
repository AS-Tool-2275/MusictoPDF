"""Streamlit acceptance tests for source previews and HOMR readiness UX."""
from __future__ import annotations

from io import BytesIO
import json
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

    def test_omr_json_upload_exposes_review_overlay_and_musicxml_bridge_controls(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        with patch(
            "scoreflow.recognition.homr_engine.shutil.which",
            return_value=None,
        ):
            app = AppTest.from_file(str(app_path), default_timeout=60).run()
            self.assertFalse(app.exception, msg=str(app.exception))

            source_bytes = make_png()
            app.file_uploader[0].set_value(("source.png", source_bytes, "image/png"))
            app.run()
            app.button[0].click().run()
            self.assertFalse(app.exception, msg=str(app.exception))

            source_analysis = app.session_state["source_analysis"]
            payload = {
                "schema_version": 1,
                "engine_id": "streamlit-app-test",
                "source_sha256": source_analysis.source_sha256,
                "pages": [{
                    "page_index": 0,
                    "page_image_sha256": source_analysis.pages[0].image_sha256,
                    "symbols": [{
                        "bbox": {"x": .25, "y": .30, "width": .03, "height": .03},
                        "confidence": .93,
                        "staff_index": 1,
                        "voice": "1",
                        "source_order": 0,
                        "measure_number": "1",
                        "onset": {"numerator": 0, "denominator": 1},
                        "pitch": {
                            "step": "C",
                            "octave": 4,
                            "alter": {"numerator": 0, "denominator": 1},
                        },
                        "duration": {"numerator": 1, "denominator": 1},
                        "notated_type": "quarter",
                    }],
                }],
            }
            app.file_uploader(key="music_omr_json_upload").set_value((
                "omr.json",
                json.dumps(payload).encode("utf-8"),
                "application/json",
            ))
            app.run()
            app.button(key="run_music_recognition").click().run()
            self.assertFalse(app.exception, msg=str(app.exception))
            self.assertIn("music_recognition_artifact", app.session_state)
            self.assertTrue(
                any("Bằng chứng vị trí OMR" in element.value for element in app.markdown)
            )
            self.assertTrue(
                any(button.label == "Tạo MusicXML 4.0 từ OMR đã kiểm duyệt"
                    for button in app.button)
            )
            self.assertGreaterEqual(len(app.get("data_editor")), 3)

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
