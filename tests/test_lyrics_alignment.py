import unittest

from lyrics_ocr import _align_words_to_anchors


class LyricsAlignmentTests(unittest.TestCase):
    def test_nearby_high_confidence_syllable_maps_to_note(self):
        words = [{"x": 0.20, "confidence": 96}]
        anchors = [{"x": 0.205}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0.04)
        self.assertEqual(pairs, [(0, 0)])
        self.assertEqual(skipped, [])

    def test_weak_edge_of_gate_match_is_rejected(self):
        words = [{"x": 0.20, "confidence": 42}]
        anchors = [{"x": 0.24}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0.04)
        self.assertEqual(pairs, [])
        self.assertEqual(skipped, [0])

    def test_alignment_is_monotonic_and_can_skip_unused_note(self):
        words = [
            {"x": 0.10, "confidence": 95},
            {"x": 0.30, "confidence": 95},
        ]
        anchors = [{"x": 0.10}, {"x": 0.20}, {"x": 0.30}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0.04)
        self.assertEqual(pairs, [(0, 0), (1, 2)])
        self.assertEqual(skipped, [])

    def test_non_finite_confidence_is_not_treated_as_high_confidence(self):
        words = [{"x": 0.20, "confidence": float("nan")}]
        anchors = [{"x": 0.24}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0.04)
        self.assertEqual(pairs, [])
        self.assertEqual(skipped, [0])

    def test_malformed_confidence_is_conservatively_rejected_at_gate_edge(self):
        words = [{"x": 0.20, "confidence": "not-a-number"}]
        anchors = [{"x": 0.24}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0.04)
        self.assertEqual(pairs, [])
        self.assertEqual(skipped, [0])

    def test_non_positive_spatial_gate_never_maps_words(self):
        words = [{"x": 0.10, "confidence": 100}]
        anchors = [{"x": 0.10}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0)
        self.assertEqual(pairs, [])
        self.assertEqual(skipped, [0])


if __name__ == "__main__":
    unittest.main()
