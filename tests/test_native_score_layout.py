"""Tests for event-preserving 16:9 canonical score layout."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
import unittest

from scoreflow.domain.models import (
    ChordSymbol, Clef, ClefSign, Duration, KeySignature, LyricSyllable, Measure, NoteEvent,
    Pitch, ScoreDocument, TimeSignature, VerseTextLine, StaffSystem,
)
from scoreflow.layout.score_layout import ScoreLayoutConfig, ScoreLayoutError, layout_score


def sample_score(measure_count=4, *, lyrics=True):
    measures = []
    event_index = 0
    for measure_index in range(measure_count):
        events = []
        for beat, step in enumerate(("C", "D", "E", "F")):
            event_index += 1
            syllables = (LyricSyllable(("Lạy", "Chúa", "con", "đến")[beat], 1),) if lyrics else ()
            events.append(NoteEvent(
                f"n{event_index}", Duration(Fraction(1)),
                Pitch(step, 4), onset=Fraction(beat), lyrics=syllables,
            ))
        measures.append(Measure(
            f"m{measure_index+1}", str(measure_index+1), tuple(events),
            time_signature=TimeSignature(4, 4) if measure_index == 0 else None,
            key_signature=KeySignature(0) if measure_index == 0 else None,
        ))
    return ScoreDocument(
        "Bài kiểm thử", composer="ScoreFlow",
        measures=tuple(measures),
        clefs={1: Clef(ClefSign.G, 2)},
    )


class ScoreLayoutTests(unittest.TestCase):
    def test_creates_widescreen_systems_without_changing_event_ids_or_order(self):
        score = sample_score(4)
        plan = layout_score(score)
        self.assertEqual(plan.page_width_px / plan.page_height_px, 16 / 9)
        self.assertEqual(plan.page_count, 1)
        self.assertEqual(len(plan.systems), 2)
        self.assertEqual(plan.source_event_ids,
                         tuple(event.event_id for measure in score.measures for event in measure.events))
        self.assertEqual(len({item.event_id for item in plan.events}), len(plan.source_event_ids))
        self.assertTrue(all(item.page_index == 0 for item in plan.events))
        self.assertTrue(all(item.x >= 300 for item in plan.events))
        self.assertEqual(len(plan.text_first_layouts), 1)
        self.assertTrue(plan.text_first_layouts[0].layout.text_complete)
        self.assertEqual(len(plan.text_first_layouts[0].layout.lines), 2)
        self.assertEqual(len(plan.verse_separators), 2)
        self.assertTrue(all(item.gap_px == 20 for item in plan.verse_separators))

    def test_inherits_meter_and_key_signature_state_between_measures(self):
        score = sample_score(2, lyrics=False)
        plan = layout_score(score)
        self.assertTrue(all(item.time_signature.numerator == 4 for item in plan.measures))
        self.assertTrue(all(item.key_signature.fifths == 0 for item in plan.measures))

    def test_unanchored_verse_text_is_blocked_instead_of_floating(self):
        score = sample_score(1, lyrics=False)
        score = ScoreDocument(
            score.title, measures=score.measures,
            systems=(StaffSystem("system-1", ("m1",), 1, 0),),
            verse_lines=(VerseTextLine(1, "system-1", "Lạy Chúa", 0),),
            clefs=score.clefs,
        )
        with self.assertRaisesRegex(ScoreLayoutError, "mapped to canonical note event IDs"):
            layout_score(score)

    def test_missing_clef_blocks_pitched_note_placement(self):
        score = sample_score(1, lyrics=False)
        score = ScoreDocument(score.title, measures=score.measures)
        with self.assertRaisesRegex(ScoreLayoutError, "no confirmed clef"):
            layout_score(score)

    def test_unsupported_page_aspect_ratio_is_rejected(self):
        with self.assertRaises(ValueError):
            ScoreLayoutConfig(page_width_px=1000, page_height_px=1000)

    def test_content_aware_measure_widths_give_more_space_to_long_lyrics(self):
        score = sample_score(4)
        measures = list(score.measures)
        first_measure = measures[0]
        first_events = list(first_measure.events)
        first_events[0] = replace(
            first_events[0],
            lyrics=(LyricSyllable("HồngânChúaBanMuônƠn", 1),),
        )
        measures[0] = replace(first_measure, events=tuple(first_events))
        score = replace(score, measures=tuple(measures))

        plan = layout_score(score)
        widths = {item.measure_id: item.width for item in plan.measures}
        self.assertGreater(widths["m1"], widths["m2"])
        self.assertEqual(
            tuple(item.measure_id for item in plan.measures),
            ("m1", "m2", "m3", "m4"),
        )

    def test_content_width_excess_blocks_instead_of_shrinking_or_moving_chords(self):
        score = sample_score(4, lyrics=False)
        measures = list(score.measures)
        first_measure = measures[0]
        first_events = first_measure.events
        measures[0] = replace(
            first_measure,
            chords=(
                ChordSymbol("c1", "X" * 120, anchor_event_id=first_events[0].event_id),
                ChordSymbol("c2", "Am", anchor_event_id=first_events[1].event_id),
            ),
        )
        score = replace(score, measures=tuple(measures))

        with self.assertRaisesRegex(ScoreLayoutError, "Content-aware measure widths exceed"):
            layout_score(score)

    def test_2027_vertical_packing_allows_five_single_verse_systems_per_page(self):
        score = sample_score(20, lyrics=True)
        plan = layout_score(score)
        systems_per_page = {}
        for system in plan.systems:
            systems_per_page[system.page_index] = systems_per_page.get(system.page_index, 0) + 1

        self.assertEqual(plan.page_count, 2)
        self.assertEqual(systems_per_page, {0: 5, 1: 5})


if __name__ == "__main__":
    unittest.main()
