"""Acceptance tests for the Python-native source analyzer."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import unittest

import pymupdf
from PIL import Image, ImageDraw

from scoreflow.source import (
    SourceAnalysisError,
    SourceAnalyzerConfig,
    SourceFormat,
    analyze_source,
)
from scoreflow.source.staff_detection import detect_staff_groups


def make_score_image(*, line_count: int = 5) -> Image.Image:
    image = Image.new("RGB", (500, 700), "white")
    draw = ImageDraw.Draw(image)
    for index in range(line_count):
        y = 180 + index * 15
        draw.line((40, y, 460, y), fill="black", width=2)
    return image


def to_png_bytes(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def make_pdf(page_count: int = 1, *, width: float = 612, height: float = 792) -> bytes:
    document = pymupdf.open()
    for _ in range(page_count):
        page = document.new_page(width=width, height=height)
        if width < 1000:
            for index in range(5):
                y = 180 + index * 15
                page.draw_line((50, y), (562, y), color=(0, 0, 0), width=1)
    payload = document.tobytes()
    document.close()
    return payload


class NativeSourceAnalysisTests(unittest.TestCase):
    def test_png_is_detected_and_original_hash_is_retained(self):
        payload = to_png_bytes(make_score_image())
        result = analyze_source(payload, "score.png")
        self.assertEqual(result.source_format, SourceFormat.PNG)
        self.assertEqual(result.source_sha256, sha256(payload).hexdigest())
        self.assertEqual(result.pages[0].pixel_width, 500)
        self.assertEqual(result.pages[0].pixel_height, 700)
        self.assertEqual(len(result.pages[0].staff_groups), 1)
        self.assertTrue(result.to_dict()["source_immutable"])

    def test_staff_detector_does_not_invent_a_fifth_line(self):
        self.assertEqual(detect_staff_groups(make_score_image(line_count=4)), ())

    def test_pdf_is_rasterized_at_requested_dpi(self):
        payload = make_pdf()
        result = analyze_source(payload, "choir.pdf", config=SourceAnalyzerConfig(dpi=72))
        self.assertEqual(result.source_format, SourceFormat.PDF)
        self.assertEqual(result.pages[0].pixel_width, 612)
        self.assertEqual(result.pages[0].pixel_height, 792)
        self.assertEqual(result.pages[0].dpi, 72)
        self.assertEqual(len(result.pages[0].staff_groups), 1)

    def test_pdf_page_limit_is_enforced(self):
        with self.assertRaises(SourceAnalysisError):
            analyze_source(
                make_pdf(page_count=2),
                "too-many-pages.pdf",
                config=SourceAnalyzerConfig(max_pages=1),
            )

    def test_pdf_pixel_budget_is_checked_before_rasterization(self):
        payload = make_pdf(width=2500, height=2500)
        with self.assertRaisesRegex(SourceAnalysisError, "pixel"):
            analyze_source(
                payload,
                "oversized-page.pdf",
                config=SourceAnalyzerConfig(dpi=200, max_pixels_per_page=40_000_000),
            )

    def test_upload_size_limit_is_enforced_before_decoding(self):
        with self.assertRaises(SourceAnalysisError):
            analyze_source(
                b"x" * 128,
                "oversized.png",
                config=SourceAnalyzerConfig(max_upload_bytes=64),
            )

    def test_unsupported_or_corrupt_bytes_are_rejected(self):
        with self.assertRaises(SourceAnalysisError):
            analyze_source(b"not a supported source", "unknown.bin")

    def test_non_score_image_is_ingested_but_staff_detection_requests_review(self):
        payload = to_png_bytes(Image.new("RGB", (320, 240), "white"))
        result = analyze_source(payload, "blank-page.png")
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.staff_detection_status, "REVIEW")
        self.assertEqual(len(result.pages), 1)

    def test_tiff_multiple_frames_are_counted_as_pages(self):
        first = make_score_image()
        second = Image.new("RGB", (500, 700), "white")
        buffer = BytesIO()
        first.save(buffer, format="TIFF", save_all=True, append_images=[second])
        result = analyze_source(buffer.getvalue(), "two-pages.tiff")
        self.assertEqual(result.source_format, SourceFormat.TIFF)
        self.assertEqual(len(result.pages), 2)
        self.assertEqual(result.staff_detection_status, "PASS")


if __name__ == "__main__":
    unittest.main()
