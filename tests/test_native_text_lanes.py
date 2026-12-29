"""Tests for conservative OCR text-lane candidate classification."""
from __future__ import annotations

from io import BytesIO
import unittest

from PIL import Image, ImageDraw

from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.text_lanes import classify_text_lanes
from scoreflow.recognition.contracts import RecognitionStatus, TextRecognitionArtifact, TextRole, TextSpan
from scoreflow.source import analyze_source


def make_source(blank: bool = False):
    image = Image.new("RGB", (500, 700), "white")
    if not blank:
        draw = ImageDraw.Draw(image)
        for index in range(5):
            y = 180 + index * 15
            draw.line((40, y, 460, y), fill="black", width=2)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return analyze_source(buffer.getvalue(), "page.png")


def make_span(source, span_id: str, text: str, x: int, y: int, width: int, height: int):
    page = source.pages[0]
    evidence = SourceEvidence(
        source_sha256=source.source_sha256,
        page_image_sha256=page.image_sha256,
        page_index=0,
        bbox=NormalizedBoundingBox(
            x / page.pixel_width, y / page.pixel_height,
            width / page.pixel_width, height / page.pixel_height,
        ),
        region_label="paddleocr-unclassified-text",
    )
    return TextSpan(
        span_id, text, TextRole.UNKNOWN, 0.9, RecognitionStatus.REVIEW,
        evidence, source_order=0,
    )


class NativeTextLaneClassifierTests(unittest.TestCase):
    def test_chord_lyric_verse_marker_and_header_are_separated_conservatively(self):
        source = make_source()
        raw = TextRecognitionArtifact(
            source.source_sha256, "paddleocr-test",
            (
                make_span(source, "chord", "Am", 100, 140, 30, 15),
                make_span(source, "lyric", "Thương nhau", 100, 260, 160, 20),
                make_span(source, "verse", "1.", 20, 260, 15, 20),
                make_span(source, "header", "Lúa và cỏ lùng", 80, 20, 180, 24),
            ),
        )
        classified = classify_text_lanes(source, raw)
        by_id = {span.span_id: span for span in classified.spans}
        self.assertEqual(by_id["chord"].role, TextRole.CHORD)
        self.assertEqual(by_id["lyric"].role, TextRole.LYRIC)
        self.assertEqual(by_id["verse"].role, TextRole.VERSE_MARKER)
        self.assertEqual(by_id["verse"].verse_number, 1)
        self.assertEqual(by_id["header"].role, TextRole.TITLE)
        self.assertEqual(by_id["header"].status, RecognitionStatus.REVIEW)
        self.assertEqual(by_id["header"].classification_method, "first-page-header-layout-v1")
        self.assertEqual(by_id["header"].role_confidence, 0.64)
        self.assertTrue(all(s.status is RecognitionStatus.REVIEW for s in classified.spans))

    def test_chord_notation_below_staff_is_not_promoted_to_lyric(self):
        source = make_source()
        raw = TextRecognitionArtifact(
            source.source_sha256, "paddleocr-test",
            (make_span(source, "chord-low", "G/B", 100, 260, 35, 18),),
        )
        classified = classify_text_lanes(source, raw)
        self.assertEqual(classified.spans[0].role, TextRole.UNKNOWN)

    def test_blank_page_keeps_text_unclassified(self):
        source = make_source(blank=True)
        raw = TextRecognitionArtifact(
            source.source_sha256, "paddleocr-test",
            (make_span(source, "title", "Lúa và cỏ lùng", 20, 20, 180, 24),),
        )
        classified = classify_text_lanes(source, raw)
        self.assertEqual(classified.spans[0].role, TextRole.UNKNOWN)

    def test_source_hash_mismatch_is_rejected(self):
        source = make_source()
        wrong_hash = "c" * 64
        page = source.pages[0]
        evidence = SourceEvidence(
            wrong_hash, page.image_sha256, 0, NormalizedBoundingBox(0.1, 0.1, 0.2, 0.05)
        )
        span = TextSpan(
            "wrong-source", "text", TextRole.UNKNOWN, 0.9,
            RecognitionStatus.REVIEW, evidence, source_order=0,
        )
        artifact = TextRecognitionArtifact(wrong_hash, "other-source", (span,))
        with self.assertRaisesRegex(ValueError, "different source"):
            classify_text_lanes(source, artifact)

    def test_page_raster_hash_mismatch_is_rejected(self):
        source = make_source()
        page = source.pages[0]
        evidence = SourceEvidence(
            source.source_sha256, "f" * 64, 0, NormalizedBoundingBox(0.1, 0.2, 0.1, 0.03)
        )
        span = TextSpan(
            "wrong-page-raster", "Am", TextRole.UNKNOWN, 0.9,
            RecognitionStatus.REVIEW, evidence, source_order=0,
        )
        artifact = TextRecognitionArtifact(source.source_sha256, "ocr", (span,))
        with self.assertRaisesRegex(ValueError, "page-image hash"):
            classify_text_lanes(source, artifact)

    def test_zero_is_not_interpreted_as_a_verse_number(self):
        source = make_source()
        raw = TextRecognitionArtifact(
            source.source_sha256, "paddleocr-test",
            (make_span(source, "zero-marker", "0.", 20, 260, 15, 20),),
        )
        classified = classify_text_lanes(source, raw)
        self.assertNotEqual(classified.spans[0].role, TextRole.VERSE_MARKER)


if __name__ == "__main__":
    unittest.main()
