"""Acceptance tests for the 31 px text-first lyric layout."""
from __future__ import annotations

import unittest

from scoreflow.layout.text_first import (
    LayoutStatus,
    LyricToken,
    TextFirstLayoutConfig,
    TextLayoutOverflow,
    TextLineInput,
    layout_verse_text,
    notes_phase_ready,
)


def line(verse, system, order, y, width, words):
    return TextLineInput(
        verse_number=verse,
        system_id=system,
        source_order=order,
        top_y=y,
        available_width_px=width,
        tokens=tuple(
            LyricToken(text, source_order=index)
            for index, text in enumerate(words)
        ),
    )


class TextFirstLayoutTests(unittest.TestCase):
    def test_lays_out_all_system_lines_at_fixed_31px_and_preserves_order(self):
        plan = layout_verse_text(
            [
                line(1, "system-1", 0, 100, 900, ["Lạy", "Chúa", "con", "đến"]),
                line(1, "system-2", 1, 420, 900, ["xin", "nghe", "lời", "con"]),
                line(1, "system-3", 2, 740, 900, ["đường", "đời", "con", "đi"]),
            ]
        )
        self.assertEqual(plan.status, LayoutStatus.PASS)
        self.assertEqual(plan.font_size_px, 31)
        self.assertEqual([item.system_id for item in plan.lines],
                         ["system-1", "system-2", "system-3"])
        self.assertEqual(len(plan.font_sha256), 64)
        for row in plan.lines:
            self.assertTrue(all(
                current.x >= previous.right + plan.word_gap_px - 1e-6
                for previous, current in zip(row.placements, row.placements[1:])
            ))
            self.assertLessEqual(row.used_width_px, row.available_width_px)

    def test_respects_source_left_margin(self):
        request = TextLineInput(
            verse_number=1,
            system_id="system-1",
            source_order=0,
            top_y=100,
            available_width_px=400,
            tokens=(LyricToken("Lạy", 0), LyricToken("Chúa", 1)),
            left_x=72,
        )
        plan = layout_verse_text([request])
        self.assertEqual(plan.lines[0].placements[0].x, 72)

    def test_overflow_is_reviewed_by_failing_closed_not_shrinking(self):
        with self.assertRaisesRegex(TextLayoutOverflow, "No shrinking or overlapping"):
            layout_verse_text([
                line(1, "system-1", 0, 100, 80, ["Một", "câu", "lời", "ca", "rất", "dài"])
            ])

    def test_verse_separator_is_exactly_20px_below_last_text_extent(self):
        plan = layout_verse_text([
            line(1, "system-1", 0, 100, 900, ["Lạy", "Chúa"]),
            line(1, "system-2", 1, 300, 900, ["xin", "nghe"]),
        ])
        last_bottom = max(
            placement.bottom
            for row in plan.lines
            for placement in row.placements
        )
        self.assertAlmostEqual(plan.separator_y - last_bottom, 20.0)

    def test_notes_are_blocked_until_all_system_lines_of_current_verse_are_done(self):
        verse1 = layout_verse_text([
            line(1, "system-1", 0, 100, 900, ["Lạy", "Chúa"]),
            line(1, "system-2", 1, 300, 900, ["xin", "nghe"]),
        ])
        self.assertTrue(notes_phase_ready([verse1], verse_number=1))
        self.assertFalse(notes_phase_ready([verse1], verse_number=2))

    def test_each_verse_can_be_completed_before_its_own_notes_phase(self):
        verse1 = layout_verse_text([line(1, "system-1", 0, 100, 900, ["Lạy", "Chúa"])])
        verse2 = layout_verse_text([line(2, "system-1", 0, 300, 900, ["Con", "tin"])])
        self.assertTrue(notes_phase_ready([verse1], verse_number=1))
        self.assertTrue(notes_phase_ready([verse1, verse2], verse_number=2))

    def test_rejects_mixed_verses_in_one_layout_call(self):
        with self.assertRaisesRegex(ValueError, "exactly one verse"):
            layout_verse_text([
                line(1, "system-1", 0, 100, 900, ["Lạy"]),
                line(2, "system-2", 1, 300, 900, ["Chúa"]),
            ])

    def test_vietnamese_lyric_tokenizer_preserves_syllables_and_punctuation(self):
        from scoreflow.layout.text_first import tokenize_vietnamese_lyric
        tokens = tokenize_vietnamese_lyric("  Lạy   Chúa, con đến! ", source_order_start=5)
        self.assertEqual([token.text for token in tokens], ["Lạy", "Chúa,", "con", "đến!"])
        self.assertEqual([token.source_order for token in tokens], [5, 6, 7, 8])

    def test_vietnamese_lyric_tokenizer_rejects_empty_input(self):
        from scoreflow.layout.text_first import tokenize_vietnamese_lyric
        with self.assertRaisesRegex(ValueError, "at least one syllable"):
            tokenize_vietnamese_lyric("   ")

    def test_fixed_font_size_cannot_be_silently_changed(self):
        with self.assertRaisesRegex(ValueError, "fixes lyric text at 31 px"):
            TextFirstLayoutConfig(font_size_px=28)


if __name__ == "__main__":
    unittest.main()
