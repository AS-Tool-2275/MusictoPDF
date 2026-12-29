"""Tests for conservative staff-relative OCR text classification."""
from __future__ import annotations

import unittest

from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)
from scoreflow.recognition.text_semantics import classify_text_artifact
from scoreflow.source.models import PageAnalysis, StaffGroupCandidate


SOURCE_HASH = "b" * 64
PAGE_HASH = "a" * 64


def page():
    staff = StaffGroupCandidate(
        staff_index=1,
        line_y_positions=(100, 110, 120, 130, 140),
        x_start=20,
        x_end=380,
        spacing_px=10.0,
        confidence=0.95,
    )
    return PageAnalysis(
        page_index=0,
        source_page_number=1,
        pixel_width=400,
        pixel_height=500,
        dpi=200,
        page_width_points=None,
        page_height_points=None,
        rotation_degrees=0,
        image_sha256=PAGE_HASH,
        staff_groups=(staff,),
        png_bytes=b"",
    )


def span(text, y, height=0.04, confidence=0.95):
    return TextSpan(
        span_id=f"span-{text}-{y}",
        text=text,
        role=TextRole.UNKNOWN,
        confidence=confidence,
        status=RecognitionStatus.REVIEW,
        evidence=SourceEvidence(
            source_sha256=SOURCE_HASH,
            page_image_sha256=PAGE_HASH,
            page_index=0,
            bbox=NormalizedBoundingBox(x=0.15, y=y, width=0.4, height=height),
            region_label="test",
        ),
        source_order=0,
    )


class TextSemanticClassificationTests(unittest.TestCase):
    def classify(self, candidate):
        artifact = TextRecognitionArtifact(
            source_sha256=SOURCE_HASH,
            producer_id="test-ocr",
            spans=(candidate,),
        )
        return classify_text_artifact(artifact, [page()]).spans[0]

    def test_text_below_staff_is_suggested_as_lyric_but_not_confirmed(self):
        result = self.classify(span("Lạy Chúa con", 0.31, 0.05))
        self.assertEqual(result.role, TextRole.LYRIC)
        self.assertEqual(result.staff_index, 1)
        self.assertEqual(result.status, RecognitionStatus.REVIEW)

    def test_chord_symbol_above_staff_is_suggested_as_chord(self):
        result = self.classify(span("Am7", 0.10, 0.03))
        self.assertEqual(result.role, TextRole.CHORD)
        self.assertEqual(result.status, RecognitionStatus.REVIEW)

    def test_low_confidence_text_remains_unknown(self):
        result = self.classify(span("Lạy Chúa", 0.31, 0.05, confidence=0.2))
        self.assertEqual(result.role, TextRole.UNKNOWN)

    def test_text_outside_header_and_staff_lanes_remains_unknown(self):
        from dataclasses import replace
        candidate = span("Tên bài hát", 0.01, 0.04)
        candidate = replace(
            candidate,
            evidence=replace(candidate.evidence, bbox=NormalizedBoundingBox(0.01, 0.01, 0.18, 0.04)),
        )
        result = self.classify(candidate)
        self.assertEqual(result.role, TextRole.UNKNOWN)

    def test_rejected_text_is_never_reclassified(self):
        candidate = span("Lạy Chúa", 0.31, 0.05)
        from dataclasses import replace
        candidate = replace(candidate, status=RecognitionStatus.REJECTED)
        result = self.classify(candidate)
        self.assertEqual(result.status, RecognitionStatus.REJECTED)
        self.assertEqual(result.role, TextRole.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
