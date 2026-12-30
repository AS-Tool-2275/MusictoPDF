"""Tests for the review-first Music Recognition Agent."""
from __future__ import annotations

from fractions import Fraction
from io import BytesIO
import unittest

from PIL import Image

from scoreflow.domain.models import (
    Accidental, Clef, ClefSign, Duration, KeySignature, Pitch, TimeSignature,
)
from scoreflow.evidence import NormalizedBoundingBox
from scoreflow.recognition.contracts import RecognitionStatus
from scoreflow.recognition.music_agent import (
    MusicMeasureObservation,
    MusicPageObservations,
    MusicRecognitionAgent,
    MusicRecognitionAgentConfig,
    MusicSymbolObservation,
)
from scoreflow.recognition.music_evaluation import evaluate_music_recognition
from scoreflow.recognition.json_music_engine import JSONMusicRecognitionEngine, MusicEnginePayloadError
from scoreflow.recognition.music_review import MusicReviewDecision, apply_music_reviews
from scoreflow.recognition.preview import render_music_overlay
from scoreflow.source import analyze_source


def make_source():
    image = Image.new("RGB", (400, 300), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    return analyze_source(output.getvalue(), "music-fixture.png")


class FakeMusicEngine:
    engine_id = "fake-omr-v1"

    def __init__(self, symbols=(), measures=(), warnings=()):
        self.symbols = tuple(symbols)
        self.measures = tuple(measures)
        self.warnings = tuple(warnings)
        self.calls = []

    def recognize_page(self, page):
        self.calls.append(page.page_index)
        return MusicPageObservations(
            page_index=page.page_index,
            page_image_sha256=page.image_sha256,
            symbols=self.symbols,
            measures=self.measures,
            warnings=self.warnings,
        )


class MusicRecognitionAgentTests(unittest.TestCase):
    def test_agent_emits_review_candidates_with_exact_pitch_duration_and_evidence(self):
        source = make_source()
        observation = MusicSymbolObservation(
            page_index=0,
            bbox=NormalizedBoundingBox(.20, .30, .04, .06),
            polygon=((.20, .30), (.24, .30), (.24, .36), (.20, .36)),
            confidence=.97,
            staff_index=1,
            source_order=0,
            pitch=Pitch("C", 5, Fraction(1, 2)),
            duration=Duration(Fraction(3, 2)),
            voice="1",
            onset=Fraction(3, 2),
            accidental=Accidental.SHARP,
            notated_type="quarter",
            dots=1,
            tie_start=True,
            beam_group_id="beam-1",
            measure_number="1",
        )
        engine = FakeMusicEngine(symbols=(observation,))
        artifact = MusicRecognitionAgent(engine).recognize(source)
        self.assertEqual(engine.calls, [0])
        self.assertEqual(len(artifact.candidates), 1)
        candidate = artifact.candidates[0]
        self.assertEqual(candidate.status, RecognitionStatus.REVIEW)
        self.assertEqual(candidate.pitch, observation.pitch)
        self.assertEqual(candidate.duration.quarter_units, Fraction(3, 2))
        self.assertEqual(candidate.onset, Fraction(3, 2))
        self.assertEqual(candidate.accidental, Accidental.SHARP)
        self.assertEqual(candidate.dots, 1)
        self.assertTrue(candidate.tie_start)
        self.assertEqual(candidate.evidence.source_sha256, source.source_sha256)
        self.assertEqual(candidate.evidence.page_image_sha256, source.pages[0].image_sha256)
        self.assertEqual(candidate.evidence.polygon, observation.polygon)

    def test_agent_keeps_measure_clef_key_and_meter_as_review_candidates(self):
        source = make_source()
        measure = MusicMeasureObservation(
            page_index=0,
            measure_number="1",
            staff_index=1,
            source_order=0,
            bbox=NormalizedBoundingBox(.1, .2, .8, .2),
            confidence=.9,
            time_signature=TimeSignature(3, 4),
            key_signature=KeySignature(2, "major"),
            clef=Clef(ClefSign.G, 2),
        )
        artifact = MusicRecognitionAgent(FakeMusicEngine(measures=(measure,))).recognize(source)
        self.assertEqual(len(artifact.measure_candidates), 1)
        candidate = artifact.measure_candidates[0]
        self.assertEqual(candidate.status, RecognitionStatus.REVIEW)
        self.assertEqual(candidate.time_signature, TimeSignature(3, 4))
        self.assertEqual(candidate.key_signature, KeySignature(2, "major"))
        self.assertEqual(candidate.clef, Clef(ClefSign.G, 2))

    def test_human_review_confirms_corrected_pitch_and_duration_without_mutating_raw_artifact(self):
        source = make_source()
        observation = MusicSymbolObservation(
            0, NormalizedBoundingBox(.1, .2, .05, .05), .91, 1, 0,
            pitch=Pitch("C", 4), duration=Duration(Fraction(1, 1)),
        )
        artifact = MusicRecognitionAgent(FakeMusicEngine(symbols=(observation,))).recognize(source)
        reviewed = apply_music_reviews(artifact, (
            MusicReviewDecision(
                event_id="p1-event-1",
                status=RecognitionStatus.CONFIRMED,
                reviewer_id="choir-review-01",
                note="Đối chiếu ảnh nguồn: nốt D4, trường độ móc đơn.",
                pitch=Pitch("D", 4),
                duration=Duration(Fraction(1, 2)),
            ),
        ))
        self.assertEqual(artifact.candidates[0].pitch, Pitch("C", 4))
        self.assertEqual(artifact.candidates[0].status, RecognitionStatus.REVIEW)
        candidate = reviewed.candidates[0]
        self.assertEqual(candidate.pitch, Pitch("D", 4))
        self.assertEqual(candidate.duration.quarter_units, Fraction(1, 2))
        self.assertEqual(candidate.engine_pitch, Pitch("C", 4))
        self.assertEqual(candidate.engine_duration.quarter_units, Fraction(1, 1))
        self.assertEqual(candidate.reviewed_by, "choir-review-01")
        self.assertEqual(candidate.status, RecognitionStatus.CONFIRMED)

    def test_human_review_requires_complete_confirmed_music_event(self):
        with self.assertRaisesRegex(ValueError, "exact duration"):
            MusicReviewDecision("event", RecognitionStatus.CONFIRMED, "reviewer")
        with self.assertRaisesRegex(ValueError, "requires a pitch"):
            MusicReviewDecision(
                "event", RecognitionStatus.CONFIRMED, "reviewer",
                duration=Duration(Fraction(1, 1)),
            )

    def test_human_review_can_reject_or_reopen_without_losing_engine_hypothesis(self):
        source = make_source()
        observation = MusicSymbolObservation(
            0, NormalizedBoundingBox(.1, .2, .05, .05), .91, 1, 0,
            pitch=Pitch("E", 4), duration=Duration(Fraction(1, 1)),
        )
        artifact = MusicRecognitionAgent(FakeMusicEngine(symbols=(observation,))).recognize(source)
        rejected = apply_music_reviews(artifact, (
            MusicReviewDecision("p1-event-1", RecognitionStatus.REJECTED, "reviewer", "Không phải nốt."),
        ))
        reopened = apply_music_reviews(rejected, (
            MusicReviewDecision("p1-event-1", RecognitionStatus.REVIEW, "reviewer-2", "Cần xem lại."),
        ))
        self.assertEqual(rejected.candidates[0].status, RecognitionStatus.REJECTED)
        self.assertEqual(reopened.candidates[0].status, RecognitionStatus.REVIEW)
        self.assertEqual(reopened.candidates[0].pitch, Pitch("E", 4))
        self.assertEqual(reopened.candidates[0].engine_pitch, Pitch("E", 4))

    def test_music_evaluator_scores_detection_pitch_duration_and_rejects_unverified_reference(self):
        source = make_source()
        bbox = NormalizedBoundingBox(.1, .2, .05, .05)
        ref_observation = MusicSymbolObservation(
            0, bbox, .99, 1, 0, pitch=Pitch("C", 4),
            duration=Duration(Fraction(1, 1)),
        )
        predicted_observation = MusicSymbolObservation(
            0, bbox, .8, 1, 0, pitch=Pitch("D", 4),
            duration=Duration(Fraction(1, 2)),
        )
        raw_reference = MusicRecognitionAgent(FakeMusicEngine(symbols=(ref_observation,))).recognize(source)
        reference = apply_music_reviews(raw_reference, (
            MusicReviewDecision(
                "p1-event-1", RecognitionStatus.CONFIRMED, "expert",
                pitch=Pitch("C", 4), duration=Duration(Fraction(1, 1)),
            ),
        ))
        predicted = MusicRecognitionAgent(FakeMusicEngine(symbols=(predicted_observation,))).recognize(source)
        metrics = evaluate_music_recognition(reference, predicted)
        self.assertEqual(metrics.true_positive, 1)
        self.assertEqual(metrics.false_positive, 0)
        self.assertEqual(metrics.false_negative, 0)
        self.assertEqual(metrics.precision, 1.0)
        self.assertEqual(metrics.recall, 1.0)
        self.assertEqual(metrics.pitch_accuracy, 0.0)
        self.assertEqual(metrics.duration_accuracy, 0.0)
        with self.assertRaisesRegex(ValueError, "human-confirmed"):
            evaluate_music_recognition(raw_reference, predicted)

    def test_music_evaluator_requires_same_source_and_valid_iou(self):
        source = make_source()
        bbox = NormalizedBoundingBox(.1, .2, .05, .05)
        obs = MusicSymbolObservation(0, bbox, .9, 1, 0, pitch=Pitch("C", 4))
        artifact = MusicRecognitionAgent(FakeMusicEngine(symbols=(obs,))).recognize(source)
        confirmed = apply_music_reviews(artifact, (
            MusicReviewDecision("p1-event-1", RecognitionStatus.CONFIRMED, "expert",
                                pitch=Pitch("C", 4), duration=Duration(Fraction(1, 1))),
        ))
        with self.assertRaisesRegex(ValueError, "same source"):
            evaluate_music_recognition(
                confirmed,
                type(artifact)("c" * 64, "other", ()),
            )
        with self.assertRaisesRegex(ValueError, "iou_threshold"):
            evaluate_music_recognition(confirmed, artifact, iou_threshold=0)

    def test_json_bridge_loads_source_bound_omr_payload(self):
        source = make_source()
        payload = {
            "schema_version": 1,
            "engine_id": "external-omr",
            "source_sha256": source.source_sha256,
            "pages": [{
                "page_index": 0,
                "page_image_sha256": source.pages[0].image_sha256,
                "symbols": [{
                    "bbox": {"x": .1, "y": .2, "width": .05, "height": .05},
                    "confidence": .91,
                    "staff_index": 1,
                    "source_order": 0,
                    "pitch": {"step": "C", "octave": 4, "alter": {"numerator": 0, "denominator": 1}},
                    "duration": {"numerator": 1, "denominator": 2},
                }],
            }],
        }
        import json
        engine = JSONMusicRecognitionEngine(
            json.dumps(payload), expected_source_sha256=source.source_sha256
        )
        artifact = MusicRecognitionAgent(engine).recognize(source)
        self.assertEqual(artifact.producer_id, "music-recognition-agent-v1:json-bridge:external-omr")
        self.assertEqual(artifact.candidates[0].pitch, Pitch("C", 4))
        self.assertEqual(artifact.candidates[0].duration.quarter_units, Fraction(1, 2))

    def test_json_bridge_rejects_wrong_source_and_missing_pages(self):
        with self.assertRaisesRegex(MusicEnginePayloadError, "different source"):
            JSONMusicRecognitionEngine(
                '{"schema_version":1,"engine_id":"x","source_sha256":"' + "a" * 64 + '","pages":[]}',
                expected_source_sha256="b" * 64,
            )
        source = make_source()
        engine = JSONMusicRecognitionEngine(
            '{"schema_version":1,"engine_id":"x","source_sha256":"' + source.source_sha256 + '","pages":[]}',
            expected_source_sha256=source.source_sha256,
        )
        with self.assertRaisesRegex(MusicEnginePayloadError, "no page"):
            MusicRecognitionAgent(engine).recognize(source)

    def test_duplicate_measure_source_order_is_rejected(self):
        source = make_source()
        bbox = NormalizedBoundingBox(.1, .2, .8, .2)
        first = MusicMeasureObservation(0, "1", 1, 0, bbox, .9)
        second = MusicMeasureObservation(0, "2", 1, 0, bbox, .9)
        with self.assertRaisesRegex(ValueError, "duplicate measure source_order"):
            MusicRecognitionAgent(FakeMusicEngine(measures=(first, second))).recognize(source)

    def test_human_review_can_change_a_pitched_candidate_to_a_rest(self):
        source = make_source()
        observation = MusicSymbolObservation(
            0, NormalizedBoundingBox(.1, .2, .05, .05), .8, 1, 0,
            pitch=Pitch("C", 4), duration=Duration(Fraction(1, 1)),
        )
        artifact = MusicRecognitionAgent(FakeMusicEngine(symbols=(observation,))).recognize(source)
        reviewed = apply_music_reviews(artifact, (
            MusicReviewDecision(
                "p1-event-1", RecognitionStatus.REVIEW, "reviewer",
                note="Có thể là dấu lặng, cần xem lại.", is_rest=True,
            ),
        ))
        self.assertTrue(reviewed.candidates[0].is_rest)
        self.assertIsNone(reviewed.candidates[0].pitch)
        self.assertEqual(reviewed.candidates[0].engine_pitch, Pitch("C", 4))

    def test_json_bridge_rejects_non_integer_rational_components(self):
        source = make_source()
        payload = {
            "schema_version": 1,
            "engine_id": "external",
            "source_sha256": source.source_sha256,
            "pages": [{
                "page_index": 0,
                "page_image_sha256": source.pages[0].image_sha256,
                "symbols": [{
                    "bbox": {"x": .1, "y": .2, "width": .05, "height": .05},
                    "confidence": .9, "staff_index": 1, "source_order": 0,
                    "pitch": {"step": "C", "octave": 4},
                    "duration": {"numerator": 1.5, "denominator": 2},
                }],
            }],
        }
        import json
        with self.assertRaisesRegex(MusicEnginePayloadError, "must be integers"):
            JSONMusicRecognitionEngine(
                json.dumps(payload), expected_source_sha256=source.source_sha256
            )

    def test_agent_rejects_page_hash_mismatch(self):
        source = make_source()

        class WrongHashEngine(FakeMusicEngine):
            def recognize_page(self, page):
                return MusicPageObservations(page.page_index, "0" * 64)

        with self.assertRaisesRegex(ValueError, "different page raster"):
            MusicRecognitionAgent(WrongHashEngine()).recognize(source)

    def test_agent_rejects_wrong_page_index(self):
        source = make_source()

        class WrongPageEngine(FakeMusicEngine):
            def recognize_page(self, page):
                return MusicPageObservations(page.page_index + 1, page.image_sha256)

        with self.assertRaisesRegex(ValueError, "different page"):
            MusicRecognitionAgent(WrongPageEngine()).recognize(source)

    def test_agent_rejects_duplicate_source_order_on_same_page(self):
        source = make_source()
        bbox = NormalizedBoundingBox(.1, .2, .05, .05)
        one = MusicSymbolObservation(0, bbox, .9, 1, 0, pitch=Pitch("C", 4))
        two = MusicSymbolObservation(0, bbox, .8, 1, 0, pitch=Pitch("D", 4))
        with self.assertRaisesRegex(ValueError, "duplicate music source_order"):
            MusicRecognitionAgent(FakeMusicEngine(symbols=(one, two))).recognize(source)

    def test_low_confidence_is_retained_and_warned_not_discarded(self):
        source = make_source()
        observation = MusicSymbolObservation(
            0, NormalizedBoundingBox(.1, .2, .05, .05), .2, 1, 0,
            pitch=Pitch("C", 4),
        )
        artifact = MusicRecognitionAgent(
            FakeMusicEngine(symbols=(observation,)),
            MusicRecognitionAgentConfig(minimum_confidence=.7),
        ).recognize(source)
        self.assertEqual(len(artifact.candidates), 1)
        self.assertEqual(artifact.candidates[0].status, RecognitionStatus.REVIEW)
        self.assertTrue(artifact.warnings)

    def test_rest_observation_cannot_carry_pitch_and_needs_duration(self):
        with self.assertRaisesRegex(ValueError, "cannot carry a pitch"):
            MusicSymbolObservation(
                0, NormalizedBoundingBox(.1, .2, .05, .05), .9, 1, 0,
                pitch=Pitch("C", 4), duration=Duration(Fraction(1)), is_rest=True,
            )
        with self.assertRaisesRegex(ValueError, "requires a duration"):
            MusicSymbolObservation(
                0, NormalizedBoundingBox(.1, .2, .05, .05), .9, 1, 0,
                is_rest=True,
            )

    def test_human_review_can_correct_notation_accidental_and_tie_fields(self):
        source = make_source()
        observation = MusicSymbolObservation(
            0, NormalizedBoundingBox(.1, .2, .05, .05), .9, 1, 0,
            pitch=Pitch("C", 4), duration=Duration(Fraction(1)),
            notated_type="quarter",
        )
        artifact = MusicRecognitionAgent(
            FakeMusicEngine(symbols=(observation,))
        ).recognize(source)
        reviewed = apply_music_reviews(artifact, (
            MusicReviewDecision(
                "p1-event-1",
                RecognitionStatus.CONFIRMED,
                "reviewer",
                pitch=Pitch("D", 4),
                duration=Duration(Fraction(1)),
                accidental=Accidental.SHARP,
                notated_type="quarter",
                dots=0,
                tie_start=True,
                tie_stop=False,
                onset=Fraction(3, 2),
                staff_index=2,
                voice="2",
            ),
        ))
        event = reviewed.candidates[0]
        self.assertEqual(event.pitch, Pitch("D", 4))
        self.assertEqual(event.onset, Fraction(3, 2))
        self.assertEqual(event.staff_index, 2)
        self.assertEqual(event.voice, "2")
        self.assertEqual(event.accidental, Accidental.SHARP)
        self.assertEqual(event.notated_type, "quarter")
        self.assertTrue(event.tie_start)
        cleared = apply_music_reviews(reviewed, (
            MusicReviewDecision(
                "p1-event-1",
                RecognitionStatus.REVIEW,
                "reviewer-2",
                clear_accidental=True,
                tie_start=False,
            ),
        ))
        self.assertIsNone(cleared.candidates[0].accidental)
        self.assertFalse(cleared.candidates[0].tie_start)

    def test_music_overlay_is_a_source_aligned_png_with_event_label(self):
        source = make_source()
        observation = MusicSymbolObservation(
            0, NormalizedBoundingBox(.1, .2, .05, .05), .9, 1, 0,
            pitch=Pitch("C", 4), duration=Duration(Fraction(1)),
        )
        artifact = MusicRecognitionAgent(
            FakeMusicEngine(symbols=(observation,))
        ).recognize(source)
        overlay = render_music_overlay(source.pages[0], artifact)
        self.assertTrue(overlay.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))))
        with Image.open(BytesIO(overlay)) as image:
            self.assertEqual(image.size, (400, 300))
            self.assertGreater(len(image.getcolors(maxcolors=1000000) or []), 1)

    def test_artifact_json_preserves_rational_music_and_source_geometry(self):
        source = make_source()
        observation = MusicSymbolObservation(
            0, NormalizedBoundingBox(.1, .2, .05, .05), .9, 1, 0,
            pitch=Pitch("A", 4), duration=Duration(Fraction(1, 3)),
            onset=Fraction(2, 3),
        )
        data = MusicRecognitionAgent(FakeMusicEngine(symbols=(observation,))).recognize(source).to_dict()
        self.assertEqual(data["candidates"][0]["duration_quarter_units"], {"numerator": 1, "denominator": 3})
        self.assertEqual(data["candidates"][0]["onset"], {"numerator": 2, "denominator": 3})
        self.assertEqual(data["candidates"][0]["status"], "REVIEW")


if __name__ == "__main__":
    unittest.main()
