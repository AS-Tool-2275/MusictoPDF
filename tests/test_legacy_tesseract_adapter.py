from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from scoreflow.recognition.legacy_adapters import (
    propose_omr_masked_pages,
    recognize_text_with_legacy_tesseract,
)
from scoreflow.recognition.contracts import RecognitionStatus, TextRole


HASH = "a" * 64
PAGE_HASH = "b" * 64
TSV = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    "5\t1\t1\t1\t1\t1\t20\t160\t60\t20\t95\tLạy\n"
)


class LegacyTesseractAdapterTests(unittest.TestCase):
    def _source(self):
        image = Image.new("RGB", (400, 1000), "white")
        buf = BytesIO()
        image.save(buf, format="PNG")
        group = SimpleNamespace(
            staff_index=1,
            line_y_positions=(100, 110, 120, 130, 140),
            spacing_px=10.0,
            confidence=0.99,
        )
        page = SimpleNamespace(
            page_index=0, source_page_number=1, pixel_width=400, pixel_height=1000,
            image_sha256=PAGE_HASH, staff_groups=(group,), png_bytes=buf.getvalue(),
        )
        return SimpleNamespace(source_sha256=HASH, pages=(page,))

    def _runner(self, *_args, **_kwargs):
        return SimpleNamespace(returncode=0, stdout=TSV, stderr="")

    def test_text_ocr_emits_review_only_typed_spans(self):
        with patch("scoreflow.recognition.legacy_adapters.shutil.which", return_value="/usr/bin/tesseract"):
            artifact = recognize_text_with_legacy_tesseract(
                self._source(), runner=self._runner,
            )
        self.assertEqual(len(artifact.spans), 1)
        span = artifact.spans[0]
        self.assertEqual(span.role, TextRole.LYRIC)
        self.assertEqual(span.status, RecognitionStatus.REVIEW)
        self.assertEqual(span.evidence.source_sha256, HASH)

    def test_masked_omr_copy_keeps_original_source_and_reports_review(self):
        source = self._source()
        with patch("scoreflow.recognition.legacy_adapters.shutil.which", return_value="/usr/bin/tesseract"):
            artifact = recognize_text_with_legacy_tesseract(source, runner=self._runner)
        pages, report = propose_omr_masked_pages(source, artifact)
        self.assertEqual(report["status"], "REVIEW")
        self.assertTrue(report["pages"][0]["source_unchanged"])
        self.assertNotEqual(pages[0], source.pages[0].png_bytes)


if __name__ == "__main__":
    unittest.main()
