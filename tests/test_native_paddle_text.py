"""Tests for the optional PaddleOCR text adapter using a deterministic fake."""
from __future__ import annotations

from io import BytesIO
import unittest

import numpy as np
from PIL import Image

from scoreflow.recognition.contracts import RecognitionStatus, TextRole
from scoreflow.recognition.paddle_text import PaddleTextRecognitionEngine
from scoreflow.source import analyze_source


def make_source():
    image = Image.new("RGB", (400, 500), "white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return analyze_source(buffer.getvalue(), "lyric-page.png")


class FakePaddlePipeline:
    def __init__(self, result):
        self.result = result
        self.input_image = None

    def predict(self, image):
        self.input_image = image
        return self.result


class JsonResult:
    def __init__(self, payload):
        self.json = payload


class NativePaddleTextAdapterTests(unittest.TestCase):
    def test_ocr_text_becomes_unclassified_review_candidate_with_evidence(self):
        fake = FakePaddlePipeline(
            [{
                "res": {
                    "rec_texts": ["Lúa và cỏ lùng"],
                    "rec_scores": np.asarray([0.97], dtype=np.float32),
                    "rec_polys": np.asarray(
                        [[[30, 40], [180, 40], [180, 60], [30, 60]]],
                        dtype=np.int16,
                    ),
                }
            }]
        )
        source = make_source()
        artifact = PaddleTextRecognitionEngine(pipeline=fake).recognize(source)

        self.assertEqual(len(artifact.spans), 1)
        span = artifact.spans[0]
        self.assertEqual(span.text, "Lúa và cỏ lùng")
        self.assertEqual(span.role, TextRole.UNKNOWN)
        self.assertEqual(span.status, RecognitionStatus.REVIEW)
        self.assertEqual(span.evidence.source_sha256, source.source_sha256)
        self.assertAlmostEqual(span.evidence.bbox.x, 30 / 400)
        self.assertAlmostEqual(span.evidence.bbox.y, 40 / 500)
        self.assertEqual(len(span.evidence.polygon), 4)
        self.assertEqual(span.evidence.polygon[0], (30 / 400, 40 / 500))
        self.assertEqual(fake.input_image.shape, (500, 400, 3))

    def test_ocr_results_are_sorted_top_to_bottom_then_left_to_right(self):
        fake = FakePaddlePipeline(
            [{
                "res": {
                    "rec_texts": ["right", "upper-left", "lower-left"],
                    "rec_scores": np.asarray([0.8, 0.9, 0.7], dtype=np.float32),
                    "rec_polys": np.asarray(
                        [
                            [[200, 100], [250, 100], [250, 120], [200, 120]],
                            [[20, 40], [100, 40], [100, 60], [20, 60]],
                            [[20, 160], [100, 160], [100, 180], [20, 180]],
                        ],
                        dtype=np.int16,
                    ),
                }
            }]
        )
        artifact = PaddleTextRecognitionEngine(pipeline=fake).recognize(make_source())
        self.assertEqual(
            [span.text for span in artifact.spans],
            ["upper-left", "right", "lower-left"],
        )
        self.assertEqual([span.source_order for span in artifact.spans], [0, 1, 2])

    def test_result_object_json_payload_is_supported(self):
        fake = FakePaddlePipeline(
            [
                JsonResult({
                    "res": {
                        "rec_texts": ["ĐK"],
                        "rec_scores": [0.91],
                        "rec_polys": [[[10, 10], [30, 10], [30, 25], [10, 25]]],
                    }
                })
            ]
        )
        artifact = PaddleTextRecognitionEngine(pipeline=fake).recognize(make_source())
        self.assertEqual(artifact.spans[0].text, "ĐK")

    def test_empty_ocr_result_returns_an_empty_artifact(self):
        artifact = PaddleTextRecognitionEngine(
            pipeline=FakePaddlePipeline([{"res": {"rec_texts": [], "rec_scores": [], "rec_polys": []}}])
        ).recognize(make_source())
        self.assertEqual(artifact.spans, ())

    def test_non_finite_polygon_is_rejected(self):
        fake = FakePaddlePipeline(
            [{
                "res": {
                    "rec_texts": ["bad polygon"],
                    "rec_scores": [0.9],
                    "rec_polys": [[[float("nan"), 10], [30, 10], [30, 25], [10, 25]]],
                }
            }]
        )
        with self.assertRaisesRegex(ValueError, "non-finite"):
            PaddleTextRecognitionEngine(pipeline=fake).recognize(make_source())

    def test_text_without_polygon_is_rejected_instead_of_losing_provenance(self):
        fake = FakePaddlePipeline([{"res": {"rec_texts": ["text"], "rec_scores": [0.9]}}])
        with self.assertRaisesRegex(ValueError, "polygons"):
            PaddleTextRecognitionEngine(pipeline=fake).recognize(make_source())


if __name__ == "__main__":
    unittest.main()
