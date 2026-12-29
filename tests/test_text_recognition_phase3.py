"""Acceptance tests for the complete review-first Text Recognition Agent."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
from io import BytesIO
import unittest

import numpy as np
from PIL import Image

from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    RecognitionStatus, TextRecognitionArtifact, TextRole, TextSpan,
)
from scoreflow.recognition.evaluation import evaluate_text_recognition
from scoreflow.recognition.paddle_text import PaddleTextOCRConfig, PaddleTextRecognitionEngine
from scoreflow.recognition.preview import render_text_overlay
from scoreflow.recognition.review import TextReviewDecision, apply_text_reviews
from scoreflow.recognition.text_agent import (
    PaddleTextRecognitionAgent, TextRecognitionAgentConfig,
)
from scoreflow.source import analyze_source


def make_source():
    image = Image.new("RGB", (500, 700), "white")
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    for index in range(5):
        y = 180 + index * 15
        draw.line((40, y, 460, y), fill="black", width=2)
    output = BytesIO()
    image.save(output, format="PNG")
    return analyze_source(output.getvalue(), "phase3-choir-page.png")


def make_span(source, span_id, text, x, y, width, height, *,
              role=TextRole.UNKNOWN, status=RecognitionStatus.REVIEW,
              confidence=0.95, source_order=0):
    page = source.pages[0]
    evidence = SourceEvidence(
        source.source_sha256, page.image_sha256, page.page_index,
        NormalizedBoundingBox(
            x/page.pixel_width, y/page.pixel_height,
            width/page.pixel_width, height/page.pixel_height,
        ),
        "paddleocr-unclassified-text",
    )
    return TextSpan(
        span_id, text, role, confidence, status, evidence, source_order,
    )


class FakeTextEngine:
    def __init__(self, artifact):
        self.artifact = artifact
        self.calls = 0

    def recognize(self, source):
        self.calls += 1
        return self.artifact


class TextRecognitionPhase3Tests(unittest.TestCase):
    def test_classifies_title_composer_lyrics_verse_chord_and_credit_as_review(self):
        source = make_source()
        raw = TextRecognitionArtifact(
            source.source_sha256, "fake-paddle",
            (
                make_span(source, "title", "Lúa và cỏ lùng", 150, 20, 200, 30, source_order=0),
                make_span(source, "composer", "Nhạc: Nguyễn Văn A", 160, 65, 180, 18, source_order=1),
                make_span(source, "chord", "Am7", 100, 145, 30, 15, source_order=2),
                make_span(source, "marker", "1.", 20, 260, 15, 18, source_order=3),
                make_span(source, "lyric-a", "Thương nhau", 100, 260, 140, 20, source_order=4),
                make_span(source, "lyric-b", "trong tình Ngài", 250, 261, 170, 20, source_order=5),
                make_span(source, "credit", "Imprimatur: XYZ", 150, 670, 150, 15, source_order=6),
            ),
        )
        engine = FakeTextEngine(raw)
        result = PaddleTextRecognitionAgent(
            engine=engine,
            config=TextRecognitionAgentConfig(minimum_ocr_confidence=0.5),
        ).recognize(source)
        by_id = {span.span_id: span for span in result.spans}
        self.assertEqual(engine.calls, 1)
        self.assertEqual(by_id["title"].role, TextRole.TITLE)
        self.assertEqual(by_id["composer"].role, TextRole.COMPOSER)
        self.assertEqual(by_id["chord"].role, TextRole.CHORD)
        self.assertEqual(by_id["marker"].role, TextRole.VERSE_MARKER)
        self.assertEqual(by_id["marker"].verse_number, 1)
        self.assertEqual(by_id["lyric-a"].role, TextRole.LYRIC)
        self.assertEqual(by_id["lyric-b"].role, TextRole.LYRIC)
        self.assertEqual(by_id["lyric-a"].verse_number, 1)
        self.assertEqual(by_id["lyric-a"].line_index, by_id["lyric-b"].line_index)
        self.assertEqual(by_id["credit"].role, TextRole.CREDIT)
        self.assertTrue(all(span.status is RecognitionStatus.REVIEW for span in result.spans))
        self.assertNotEqual(by_id["lyric-a"].confidence, by_id["lyric-a"].role_confidence)
        self.assertTrue(by_id["lyric-a"].classification_reasons)

    def test_explicit_metadata_prefixes_work_without_header_position(self):
        source = make_source()
        raw = TextRecognitionArtifact(
            source.source_sha256, "fake",
            (
                make_span(source, "by", "Sáng tác: Trần A", 20, 500, 180, 18),
                make_span(source, "lyrics-by", "Lời: Nguyễn B", 20, 525, 180, 18, source_order=1),
            ),
        )
        from scoreflow.recognition.text_lanes import classify_text_lanes
        result = classify_text_lanes(source, raw)
        roles = {span.span_id: span.role for span in result.spans}
        self.assertEqual(roles["by"], TextRole.COMPOSER)
        self.assertEqual(roles["lyrics-by"], TextRole.CREDIT)

    def test_low_ocr_confidence_and_rejected_text_are_never_promoted(self):
        source = make_source()
        low = make_span(source, "low", "Am", 100, 145, 30, 15, confidence=0.2)
        rejected = make_span(source, "reject", "Lạy Chúa", 100, 260, 100, 20,
                             status=RecognitionStatus.REJECTED)
        raw = TextRecognitionArtifact(source.source_sha256, "fake", (low, rejected))
        from scoreflow.recognition.text_lanes import classify_text_lanes
        result = classify_text_lanes(source, raw)
        self.assertEqual(result.spans[0].role, TextRole.UNKNOWN)
        self.assertEqual(result.spans[1].role, TextRole.UNKNOWN)
        self.assertEqual(result.spans[1].status, RecognitionStatus.REJECTED)

    def test_ambiguous_adjacent_staff_matches_remain_unknown(self):
        source = make_source()
        page = source.pages[0]
        from scoreflow.source.models import StaffGroupCandidate, PageAnalysis
        ambiguous_page = replace(
            page,
            staff_groups=(
                StaffGroupCandidate(1, (100, 110, 120, 130, 140), 40, 460, 10.0, 0.95),
                StaffGroupCandidate(2, (101, 111, 121, 131, 141), 40, 460, 10.0, 0.95),
            ),
        )
        raw = TextRecognitionArtifact(
            source.source_sha256, "fake",
            (make_span(source, "ambiguous", "Alleluia", 100, 142, 100, 6),),
        )
        from scoreflow.recognition.text_lanes import classify_text_spans
        result = classify_text_spans(raw, (ambiguous_page,))
        self.assertEqual(result.spans[0].role, TextRole.UNKNOWN)

    def test_preview_overlay_is_valid_png_and_does_not_modify_source(self):
        source = make_source()
        raw = TextRecognitionArtifact(
            source.source_sha256, "fake",
            (make_span(source, "text", "Lạy Chúa", 100, 260, 100, 20),),
        )
        before_hash = source.pages[0].image_sha256
        overlay = render_text_overlay(source.pages[0], raw)
        with Image.open(BytesIO(overlay)) as image:
            self.assertEqual(image.size, (500, 700))
        self.assertEqual(source.pages[0].image_sha256, before_hash)

    def test_reference_evaluator_reports_detection_text_and_role_metrics(self):
        source = make_source()
        reference_spans = (
            make_span(source, "g1", "Lúa và cỏ lùng", 100, 260, 150, 20,
                      role=TextRole.LYRIC, status=RecognitionStatus.CONFIRMED),
            make_span(source, "g2", "Am", 100, 145, 30, 15,
                      role=TextRole.CHORD, status=RecognitionStatus.CONFIRMED, source_order=1),
        )
        predicted_spans = (
            make_span(source, "p1", "Lúa và cỏ lùng", 100, 260, 150, 20,
                      role=TextRole.LYRIC, source_order=0),
            make_span(source, "p2", "Am", 100, 145, 30, 15,
                      role=TextRole.CHORD, source_order=1),
            make_span(source, "p3", "extraneous", 350, 520, 80, 20, source_order=2),
        )
        reference = TextRecognitionArtifact(source.source_sha256, "human-reference", reference_spans)
        predicted = TextRecognitionArtifact(source.source_sha256, "text-agent", predicted_spans)
        metrics = evaluate_text_recognition(reference, predicted)
        self.assertEqual(metrics.detection_precision, 2/3)
        self.assertEqual(metrics.detection_recall, 1.0)
        self.assertEqual(metrics.detection_f1, 0.8)
        self.assertEqual(metrics.text_exact_accuracy, 1.0)
        self.assertEqual(metrics.role_accuracy, 1.0)
        self.assertEqual(metrics.unmatched_prediction_ids, ("p3",))

    def test_reference_evaluator_rejects_unconfirmed_gold_or_wrong_source(self):
        source = make_source()
        unknown = make_span(source, "u", "text", 10, 20, 20, 10)
        reference = TextRecognitionArtifact(source.source_sha256, "reference", (unknown,))
        predicted = TextRecognitionArtifact(source.source_sha256, "predicted", ())
        with self.assertRaisesRegex(ValueError, "human-confirmed"):
            evaluate_text_recognition(reference, predicted)
        confirmed = replace(unknown, role=TextRole.TITLE, status=RecognitionStatus.CONFIRMED)
        reference = TextRecognitionArtifact(source.source_sha256, "reference", (confirmed,))
        other = TextRecognitionArtifact("f" * 64, "predicted", ())
        with self.assertRaisesRegex(ValueError, "same source hash"):
            evaluate_text_recognition(reference, other)

    def test_paddle_config_validates_language_device_and_model(self):
        self.assertEqual(PaddleTextOCRConfig().language, "vi")
        self.assertEqual(PaddleTextOCRConfig().device, "cpu")
        self.assertEqual(PaddleTextOCRConfig(device="gpu:3").device, "gpu:3")
        with self.assertRaises(ValueError):
            PaddleTextOCRConfig(device="cuda")
        with self.assertRaises(ValueError):
            TextRecognitionAgentConfig(minimum_ocr_confidence=1.1)

    def test_evaluator_rejects_different_page_raster_even_with_same_source(self):
        source = make_source()
        gold = make_span(source, "gold", "Lời ca", 100, 260, 80, 20,
                         role=TextRole.LYRIC, status=RecognitionStatus.CONFIRMED)
        wrong_page_evidence = replace(gold.evidence, page_image_sha256="f" * 64)
        pred = replace(
            gold, span_id="pred", status=RecognitionStatus.REVIEW,
            evidence=wrong_page_evidence,
        )
        reference = TextRecognitionArtifact(source.source_sha256, "gold", (gold,))
        predicted = TextRecognitionArtifact(source.source_sha256, "pred", (pred,))
        with self.assertRaisesRegex(ValueError, "page-raster hash"):
            evaluate_text_recognition(reference, predicted)

    def test_source_evidence_keeps_an_immutable_normalized_polygon(self):
        source = make_source()
        page = source.pages[0]
        points = [[0.10, 0.10], [0.20, 0.10], [0.20, 0.15], [0.10, 0.15]]
        evidence = SourceEvidence(
            source.source_sha256, page.image_sha256, 0,
            NormalizedBoundingBox(0.10, 0.10, 0.10, 0.05),
            "human-region", polygon=points,
        )
        points[0][0] = 0.99
        self.assertEqual(evidence.polygon[0], (0.10, 0.10))
        with self.assertRaisesRegex(ValueError, "coordinate pairs"):
            SourceEvidence(
                source.source_sha256, page.image_sha256, 0,
                NormalizedBoundingBox(0.10, 0.10, 0.10, 0.05),
                "invalid", polygon=((0.10, 0.10, 0.11), (0.20, 0.10), (0.20, 0.15)),
            )

    def test_human_review_confirms_and_rejects_without_mutating_original_artifact(self):
        source = make_source()
        first = make_span(source, "candidate-1", "Thương nhau", 100, 260, 120, 20)
        second = make_span(source, "candidate-2", "unclear", 250, 260, 80, 20, source_order=1)
        artifact = TextRecognitionArtifact(source.source_sha256, "agent", (first, second))
        reviewed = apply_text_reviews(
            artifact,
            (
                TextReviewDecision("candidate-1", TextRole.LYRIC, RecognitionStatus.CONFIRMED, "Đã đối chiếu bản gốc."),
                TextReviewDecision("candidate-2", TextRole.UNKNOWN, RecognitionStatus.REJECTED, "Không phải nội dung bản nhạc."),
            ),
            reviewer_id="choir-review-01",
        )
        self.assertEqual(artifact.spans[0].status, RecognitionStatus.REVIEW)
        self.assertEqual(reviewed.spans[0].status, RecognitionStatus.CONFIRMED)
        self.assertEqual(reviewed.spans[0].reviewed_by, "choir-review-01")
        self.assertEqual(reviewed.spans[0].review_note, "Đã đối chiếu bản gốc.")
        self.assertEqual(reviewed.spans[0].text, first.text)
        self.assertEqual(reviewed.spans[0].evidence, first.evidence)
        self.assertEqual(reviewed.spans[1].status, RecognitionStatus.REJECTED)
        self.assertEqual(reviewed.spans[1].role, TextRole.UNKNOWN)

    def test_human_review_requires_reviewer_and_known_role_for_confirmation(self):
        source = make_source()
        span = make_span(source, "candidate", "text", 100, 260, 60, 20)
        artifact = TextRecognitionArtifact(source.source_sha256, "agent", (span,))
        with self.assertRaisesRegex(ValueError, "known semantic role"):
            TextReviewDecision("candidate", TextRole.UNKNOWN, RecognitionStatus.CONFIRMED)
        with self.assertRaisesRegex(ValueError, "reviewer_id"):
            apply_text_reviews(
                artifact,
                (TextReviewDecision("candidate", TextRole.LYRIC, RecognitionStatus.CONFIRMED),),
                reviewer_id="",
            )

    def test_human_review_can_reopen_a_confirmed_span_as_review(self):
        source = make_source()
        span = make_span(
            source, "confirmed", "Lời ca", 100, 260, 80, 20,
            role=TextRole.LYRIC, status=RecognitionStatus.CONFIRMED,
        )
        artifact = TextRecognitionArtifact(source.source_sha256, "agent", (span,))
        reopened = apply_text_reviews(
            artifact,
            (TextReviewDecision("confirmed", TextRole.UNKNOWN, RecognitionStatus.REVIEW,
                                "Cần đối chiếu lại."),),
            reviewer_id="reviewer-02",
        )
        self.assertEqual(reopened.spans[0].status, RecognitionStatus.REVIEW)
        self.assertEqual(reopened.spans[0].review_note, "Cần đối chiếu lại.")
        self.assertEqual(reopened.spans[0].reviewed_by, "reviewer-02")

    def test_human_review_rejects_unknown_or_duplicate_span_decisions(self):
        source = make_source()
        span = make_span(source, "candidate", "text", 100, 260, 60, 20)
        artifact = TextRecognitionArtifact(source.source_sha256, "agent", (span,))
        decision = TextReviewDecision("missing", TextRole.UNKNOWN, RecognitionStatus.REJECTED)
        with self.assertRaisesRegex(ValueError, "unknown spans"):
            apply_text_reviews(artifact, (decision,), reviewer_id="reviewer")
        same = TextReviewDecision("candidate", TextRole.LYRIC, RecognitionStatus.CONFIRMED)
        with self.assertRaisesRegex(ValueError, "only one review decision"):
            apply_text_reviews(artifact, (same, same), reviewer_id="reviewer")

    def test_artifact_summary_reports_role_and_status_counts(self):
        source = make_source()
        spans = (
            make_span(source, "1", "lời", 100, 260, 40, 15, role=TextRole.LYRIC),
            make_span(source, "2", "Am", 100, 145, 20, 15, role=TextRole.CHORD, source_order=1),
        )
        artifact = TextRecognitionArtifact(source.source_sha256, "agent", spans)
        summary = artifact.to_dict()
        self.assertEqual(summary["span_count"], 2)
        self.assertEqual(summary["role_counts"]["LYRIC"], 1)
        self.assertEqual(summary["status_counts"]["REVIEW"], 2)


if __name__ == "__main__":
    unittest.main()
