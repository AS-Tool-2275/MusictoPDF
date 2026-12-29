"""Tests for text-first lyric placement anchored to canonical events."""
from __future__ import annotations

import unittest

from scoreflow.layout.anchored import AnchoredLyricToken, layout_anchored_verse_text
from scoreflow.layout.text_first import TextFirstLayoutConfig, TextLayoutOverflow


class AnchoredLyricLayoutTests(unittest.TestCase):
    def test_syllables_are_centred_on_confirmed_note_anchors(self):
        tokens = (
            AnchoredLyricToken("Lạy", 1, 1, "s1", "n1", 0, 120, 300),
            AnchoredLyricToken("Chúa,", 1, 1, "s1", "n2", 1, 250, 300),
            AnchoredLyricToken("con", 1, 1, "s1", "n3", 2, 390, 300),
        )
        plan = layout_anchored_verse_text(tokens, left_bound_px=40, right_bound_px=500)
        self.assertEqual(plan.status, "PASS")
        self.assertEqual([item.event_id for item in plan.placements], ["n1", "n2", "n3"])
        for source, placed in zip(tokens, plan.placements):
            self.assertAlmostEqual(placed.x + placed.width / 2, source.anchor_x)
        self.assertEqual(plan.font_size_px, 31)
        self.assertEqual(len(plan.font_sha256), 64)

    def test_text_overflow_does_not_shrink_or_reassign_anchors(self):
        tokens = (
            AnchoredLyricToken("một", 1, 1, "s1", "n1", 0, 100, 300),
            AnchoredLyricToken("âm-tiết-rất-dài", 1, 1, "s1", "n2", 1, 110, 300),
        )
        with self.assertRaises(TextLayoutOverflow):
            layout_anchored_verse_text(tokens, left_bound_px=0, right_bound_px=300)

    def test_one_layout_call_cannot_mix_verses_or_staves(self):
        with self.assertRaises(ValueError):
            layout_anchored_verse_text((
                AnchoredLyricToken("một", 1, 1, "s1", "n1", 0, 100, 300),
                AnchoredLyricToken("hai", 2, 1, "s1", "n2", 1, 200, 300),
            ), left_bound_px=0, right_bound_px=400)
        with self.assertRaises(ValueError):
            layout_anchored_verse_text((
                AnchoredLyricToken("một", 1, 1, "s1", "n1", 0, 100, 300),
                AnchoredLyricToken("hai", 1, 2, "s1", "n2", 1, 200, 300),
            ), left_bound_px=0, right_bound_px=400)

    def test_fixed_profile_rejects_font_shrinking(self):
        with self.assertRaises(ValueError):
            TextFirstLayoutConfig(font_size_px=28)


if __name__ == "__main__":
    unittest.main()
