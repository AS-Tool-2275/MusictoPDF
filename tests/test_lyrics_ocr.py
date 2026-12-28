import json
import tempfile
import unittest
import unicodedata
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

import pymupdf as fitz
from lxml import etree

from lyrics_ocr import (
    _add_identification,
    _add_spatial_lyric_extenders,
    _add_tie_extenders,
    _add_tie_extenders_for_selected_tracks,
    _has_rest_between,
    _is_chord_line,
    _is_lyric_line,
    _source_metadata,
    _align_words_to_anchors,
    _is_plausible_vietnamese_syllable,
    _expand_vietnamese_ocr_word,
    _append_lyric,
    _merge_ocr_candidate_lines,
    _has_unmatched_lyric_between,
    _resolve_lyric_track_for_system,
    _ensure_lyric_anchor_address,
    _build_typed_note_index,
    _resolve_lyric_verse,
    _advance_chorus_state_before_row,
    recover_lyrics_from_source,
)


class LyricsOcrTests(unittest.TestCase):
    def test_chord_symbol_row_is_not_misclassified_as_lyrics(self):
        line = {
            "text": "Dm Bb F Am7",
            "words": [{"text": value} for value in ("Dm", "Bb", "F", "Am7")],
        }
        self.assertTrue(_is_chord_line(line))
        self.assertFalse(_is_lyric_line(line))

    def test_vietnamese_sentence_is_accepted_as_lyric_candidate(self):
        words = ["Hồng", "ân", "Chúa", "như", "là", "mưa", "chứa", "chan"]
        line = {
            "text": " ".join(words),
            "words": [{"text": value} for value in words],
        }
        self.assertFalse(_is_chord_line(line))
        self.assertTrue(_is_lyric_line(line))

    def test_word_to_note_alignment_is_monotonic_and_uses_horizontal_geometry(self):
        words = [
            {"text": "Hồng", "x": 0.21, "confidence": 95},
            {"text": "ân", "x": 0.42, "confidence": 91},
            {"text": "Chúa", "x": 0.78, "confidence": 94},
        ]
        anchors = [{"x": 0.22}, {"x": 0.43}, {"x": 0.79}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0.04)
        self.assertEqual(pairs, [(0, 0), (1, 1), (2, 2)])
        self.assertEqual(skipped, [])

    def test_word_alignment_preserves_source_order_when_notes_are_skipped(self):
        words = [
            {"text": "đầu", "x": 0.25, "confidence": 90},
            {"text": "giữa", "x": 0.50, "confidence": 35},
            {"text": "cuối", "x": 0.75, "confidence": 90},
        ]
        anchors = [{"x": 0.26}, {"x": 0.74}]
        pairs, skipped = _align_words_to_anchors(words, anchors, 0.04)
        self.assertEqual(pairs, [(0, 0), (2, 1)])
        self.assertEqual(skipped, [1])

    def test_vietnamese_syllable_filter_rejects_ocr_garbage_without_rejecting_lyrics(self):
        for word in ("Hồng", "ân", "Chúa", "nâng", "hồn", "Thánh", "Nhan", "thiên", "đàng", "vinh", "nguy", "cùng"):
            with self.subTest(word=word):
                self.assertTrue(_is_plausible_vietnamese_syllable(word))
        for word in ("11U11Ð", "dii", "shud", "lidilg", "Udlig", "VII1I", "_nøơuv"):
            with self.subTest(word=word):
                self.assertFalse(_is_plausible_vietnamese_syllable(word))

    def test_vietnamese_syllable_filter_accepts_additional_nuclei(self):
        for word in ("khuya", "khuỷu", "ngoài", "xoay", "khuây", "bươu", "người", "thuyền"):
            with self.subTest(word=word):
                self.assertTrue(_is_plausible_vietnamese_syllable(word))

    def test_lyric_insertion_preserves_full_vietnamese_diacritic_inventory(self):
        forms = (
            "aàáảãạăằắẳẵặâầấẩẫậ"
            "eèéẻẽẹêềếểễệ"
            "iìíỉĩị"
            "oòóỏõọôồốổỗộơờớởỡợ"
            "uùúủũụưừứửữự"
            "yỳýỷỹỵđĐ"
        )
        note = etree.fromstring(b"<note/>")
        self.assertTrue(_append_lyric(note, unicodedata.normalize("NFD", forms), 1))
        stored = note.xpath("string(./*[local-name()='lyric']/*[local-name()='text'])")
        self.assertEqual(stored, unicodedata.normalize("NFC", forms))

    def test_alternate_ocr_restores_missing_vietnamese_tone_and_shape_marks(self):
        primary = [{
            "text": "Em Tieng goi",
            "confidence": 88.0,
            "y": 0.50,
            "top": 480,
            "bottom": 520,
            "words": [
                {"text": "Em", "confidence": 90, "x": 0.20, "y": 0.50, "left": 180, "top": 480, "width": 35, "height": 40},
                {"text": "Tieng", "confidence": 78, "x": 0.42, "y": 0.50, "left": 360, "top": 480, "width": 90, "height": 40},
                {"text": "goi", "confidence": 96, "x": 0.66, "y": 0.50, "left": 590, "top": 480, "width": 55, "height": 40},
            ],
        }]
        alternate = [{
            "text": "Tiếng",
            "confidence": 65.0,
            "y": 0.50,
            "top": 481,
            "bottom": 519,
            "words": [
                {"text": "Tiếng", "confidence": 65, "x": 0.42, "y": 0.50, "left": 361, "top": 481, "width": 88, "height": 38},
            ],
        }]
        merged = _merge_ocr_candidate_lines(primary, alternate, image_height=1000)
        self.assertEqual(merged[0]["text"], "Em Tiếng goi")
        self.assertEqual(merged[0]["words"][1]["text"], "Tiếng")

    def test_alternate_ocr_can_restore_a_missing_word_in_an_existing_line(self):
        primary = [{
            "text": "Em goi",
            "confidence": 90.0,
            "y": 0.50,
            "top": 480,
            "bottom": 520,
            "words": [
                {"text": "Em", "confidence": 90, "x": 0.20, "y": 0.50, "left": 180, "top": 480, "width": 35, "height": 40},
                {"text": "goi", "confidence": 90, "x": 0.66, "y": 0.50, "left": 590, "top": 480, "width": 55, "height": 40},
            ],
        }]
        alternate = [{
            "text": "Tiếng",
            "confidence": 72.0,
            "y": 0.50,
            "top": 481,
            "bottom": 519,
            "words": [
                {"text": "Tiếng", "confidence": 72, "x": 0.42, "y": 0.50, "left": 361, "top": 481, "width": 88, "height": 38},
            ],
        }]
        merged = _merge_ocr_candidate_lines(primary, alternate, image_height=1000)
        self.assertEqual(merged[0]["text"], "Em Tiếng goi")

    def test_vietnamese_syllable_filter_allows_source_punctuation(self):
        for word in ("tiền.", "con,", "Chúa;", "vinh!", "đời…"):
            with self.subTest(word=word):
                self.assertTrue(_is_plausible_vietnamese_syllable(word))

    def test_fused_vietnamese_ocr_word_is_split_using_syllable_structure_and_geometry(self):
        word = {
            "text": "Hồngân",
            "confidence": 95.0,
            "x": 0.5,
            "x_left": 0.4,
            "x_right": 0.6,
        }
        expanded = _expand_vietnamese_ocr_word(word)
        self.assertEqual([item["text"] for item in expanded], ["Hồng", "ân"])
        self.assertLess(expanded[0]["x"], expanded[1]["x"])
        self.assertAlmostEqual(expanded[0]["x_right"], expanded[1]["x_left"])

    def test_unmatched_word_prevents_false_melisma_extender(self):
        self.assertTrue(_has_unmatched_lyric_between(0.2, 0.8, [0.48]))
        self.assertFalse(_has_unmatched_lyric_between(0.2, 0.8, [0.1, 0.9]))

    def test_melisma_extender_uses_start_continue_stop(self):
        root = etree.fromstring(
            b"""<score-partwise>
              <part-list/>
              <part id="P1">
                <measure number="1">
                  <note><pitch><step>C</step><octave>4</octave></pitch>
                    <duration>5040</duration><voice>1</voice>
                    <lyric number="1"><syllabic>single</syllabic><text>H&#7891;ng</text></lyric>
                  </note>
                  <note><pitch><step>D</step><octave>4</octave></pitch>
                    <duration>2520</duration><voice>1</voice></note>
                  <note><pitch><step>E</step><octave>4</octave></pitch>
                    <duration>2520</duration><voice>1</voice></note>
                </measure>
              </part>
            </score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        added = _add_spatial_lyric_extenders(notes[0], notes[1:], 1)
        self.assertEqual(added, 2)
        self.assertEqual(
            notes[0].xpath("string(.//*[local-name()='extend']/@type)"),
            "start",
        )
        self.assertEqual(
            notes[1].xpath("string(.//*[local-name()='extend']/@type)"),
            "continue",
        )
        self.assertEqual(
            notes[2].xpath("string(.//*[local-name()='extend']/@type)"),
            "stop",
        )

    def test_melisma_does_not_cross_a_rest(self):
        root = etree.fromstring(
            b"""<score-partwise>
              <part-list/>
              <part id="P1">
                <measure number="1">
                  <note><pitch><step>C</step><octave>4</octave></pitch>
                    <duration>5040</duration><voice>1</voice></note>
                  <note><rest/><duration>2520</duration><voice>1</voice></note>
                  <note><pitch><step>D</step><octave>4</octave></pitch>
                    <duration>2520</duration><voice>1</voice></note>
                </measure>
              </part>
            </score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        self.assertTrue(_has_rest_between(part, notes[0], notes[2]))

    def test_melisma_ignores_interleaved_other_voice_events(self):
        root = etree.fromstring(
            b"""<score-partwise>
              <part-list/>
              <part id="P1">
                <measure number="1">
                  <note><pitch><step>C</step><octave>4</octave></pitch>
                    <duration>5040</duration><voice>1</voice></note>
                  <note><pitch><step>D</step><octave>4</octave></pitch>
                    <duration>2520</duration><voice>2</voice></note>
                  <note><pitch><step>E</step><octave>4</octave></pitch>
                    <duration>2520</duration><voice>1</voice></note>
                </measure>
              </part>
            </score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        self.assertFalse(_has_rest_between(part, notes[0], notes[2]))

    def test_omr_pitch_sequence_selects_melody_voice_from_polyphonic_part(self):
        root = etree.fromstring(
            b"""<score-partwise>
              <part-list/>
              <part id="P1"><measure number="1">
                <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <backup><duration>4</duration></backup>
                <note><pitch><step>G</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice></note>
                <note><pitch><step>A</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice></note>
                <note><pitch><step>B</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice></note>
                <note><pitch><step>C</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice></note>
              </measure></part>
            </score-partwise>"""
        )
        omr_notes = [
            {"measureIndex": 0, "positionInMeasure": x, "clefBottomDiatonic": 28, "staffStep": step, "staffIndex": 0}
            for x, step in zip((0.10, 0.32, 0.58, 0.86), (0, 1, 2, 3))
        ]
        typed_note_index = _build_typed_note_index(root)
        self.assertEqual(len(typed_note_index), 8)
        result = _resolve_lyric_track_for_system(
            root.xpath("//*[local-name()='part']"),
            {
                "measures": [{"left": 0.1, "right": 0.9}],
                "notes": omr_notes,
            },
            0,
            1,
            {"measure_indices": [0]},
            typed_note_index=typed_note_index,
        )
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["selected_voice"], "1")
        self.assertEqual(len(result["anchors_by_measure"][0]), 4)
        self.assertEqual(result["candidate_scores"][0]["voice"], "1")
        anchors = result["anchors_by_measure"][0]
        self.assertEqual([item["note_index"] for item in anchors], [1, 2, 3, 4])
        self.assertEqual([item["part_id"] for item in anchors], ["P1"] * 4)
        self.assertEqual([item["voice"] for item in anchors], ["1"] * 4)
        self.assertEqual([item["staff"] for item in anchors], ["1"] * 4)
        self.assertEqual(
            [item["pitch"]["step"] for item in anchors],
            ["C", "D", "E", "F"],
        )
        self.assertEqual([item["measure_index"] for item in anchors], [0] * 4)

    def test_ambiguous_polyphonic_tracks_remain_review(self):
        part = etree.fromstring(
            b"""<part id="P1"><measure number="1">
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
              <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
              <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
              <note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
              <backup><duration>4</duration></backup>
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>2</voice></note>
              <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>2</voice></note>
              <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>2</voice></note>
              <note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration><voice>2</voice></note>
            </measure></part>"""
        )
        omr_notes = [
            {"measureIndex": 0, "positionInMeasure": x, "clefBottomDiatonic": 28, "staffStep": step, "staffIndex": 0}
            for x, step in zip((0.10, 0.32, 0.58, 0.86), (0, 1, 2, 3))
        ]
        result = _resolve_lyric_track_for_system(
            [part],
            {"measures": [{"left": 0.1, "right": 0.9}], "notes": omr_notes},
            0,
            1,
            {"measure_indices": [0]},
        )
        self.assertEqual(result["status"], "REVIEW")
        self.assertEqual(result["error"], "ambiguous_or_weak_lyric_track_match")
        self.assertEqual(result["candidate_scores"][0]["match_ratio"], 1.0)

    def test_omr_selects_matching_part_when_musicxml_has_multiple_parts(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/>
              <part id="P1"><measure number="1">
                <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
              </measure></part>
              <part id="P2"><measure number="1">
                <note><pitch><step>G</step><octave>2</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>A</step><octave>2</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>B</step><octave>2</octave></pitch><duration>1</duration><voice>1</voice></note>
              </measure></part>
            </score-partwise>"""
        )
        omr_notes = [
            {"measureIndex": 0, "positionInMeasure": x, "clefBottomDiatonic": 28, "staffStep": step, "staffIndex": 0}
            for x, step in zip((0.1, 0.5, 0.9), (0, 1, 2))
        ]
        result = _resolve_lyric_track_for_system(
            root.xpath("//*[local-name()='part']"),
            {"measures": [{"left": 0.0, "right": 1.0}], "notes": omr_notes},
            0,
            1,
            {"measure_indices": [0]},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["selected_part_id"], "P1")

    def test_melody_voice_can_change_between_systems(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1">
              <measure number="1">
                <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>
                <backup><duration>3</duration></backup>
                <note><pitch><step>G</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice></note>
                <note><pitch><step>A</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice></note>
                <note><pitch><step>B</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice></note>
              </measure>
              <measure number="2">
                <note><pitch><step>G</step><octave>3</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>A</step><octave>3</octave></pitch><duration>1</duration><voice>1</voice></note>
                <note><pitch><step>B</step><octave>3</octave></pitch><duration>1</duration><voice>1</voice></note>
                <backup><duration>3</duration></backup>
                <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>2</voice></note>
                <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>2</voice></note>
                <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>2</voice></note>
              </measure>
            </part></score-partwise>"""
        )
        omr_notes = [
            {"measureIndex": measure, "positionInMeasure": x, "clefBottomDiatonic": 28, "staffStep": step, "staffIndex": 0}
            for measure in (0, 1)
            for x, step in zip((0.1, 0.5, 0.9), (0, 1, 2))
        ]
        score = {
            "measures": [
                {"left": 0.0, "right": 0.5},
                {"left": 0.5, "right": 1.0},
            ],
            "notes": omr_notes,
        }
        parts = root.xpath("//*[local-name()='part']")
        first = _resolve_lyric_track_for_system(
            parts, score, 0, 2, {"measure_indices": [0]}
        )
        second = _resolve_lyric_track_for_system(
            parts, score, 0, 2, {"measure_indices": [1]}
        )
        self.assertEqual(first["status"], "PASS")
        self.assertEqual(second["status"], "PASS")
        self.assertEqual(first["selected_voice"], "1")
        self.assertEqual(second["selected_voice"], "2")

    def test_embedded_pdf_metadata_restores_title_and_composer(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "source.pdf"
            document = fitz.open()
            page = document.new_page()
            document.set_metadata({
                "title": "Hồng ân Chúa - Fa lê .PDF",
                "author": "Fa lê",
            })
            document.save(pdf_path)
            document.close()

            title, composer = _source_metadata([pdf_path])
            root = etree.fromstring(b"<score-partwise><part-list/><part id='P1'/></score-partwise>")
            _add_identification(root, title, composer)

            self.assertEqual(title, "Hồng ân Chúa")
            self.assertEqual(composer, "Fa lê")
            self.assertEqual(
                root.xpath("string(//*[local-name()='work-title'])"),
                "Hồng ân Chúa",
            )
            self.assertEqual(
                root.xpath("string(//*[local-name()='creator'])"),
                "Fa lê",
            )
            self.assertEqual(
                root.xpath("string(//*[local-name()='creator']/@type)"),
                "composer",
            )



    def test_tie_extender_stays_on_the_same_staff_and_voice(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1"><measure number="1">
              <note><pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><staff>1</staff>
                <tie type="start"/><lyric number="1"><text>H&#7891;ng</text></lyric>
              </note>
              <note><pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
                <duration>2520</duration><voice>2</voice><staff>1</staff><tie type="stop"/>
              </note>
              <note><pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
                <duration>2520</duration><voice>1</voice><staff>2</staff><tie type="stop"/>
              </note>
              <note><pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
                <duration>2520</duration><voice>1</voice><staff>1</staff><tie type="stop"/>
              </note>
            </measure></part></score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        self.assertEqual(_add_tie_extenders(part, notes[0], 1), 1)
        self.assertEqual(notes[1].xpath("count(./*[local-name()='lyric'])"), 0.0)
        self.assertEqual(notes[2].xpath("count(./*[local-name()='lyric'])"), 0.0)
        self.assertEqual(
            notes[3].xpath("string(./*[local-name()='lyric']/*[local-name()='extend']/@type)"),
            "stop",
        )

    def test_tie_extender_requires_exact_chromatic_pitch(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1"><measure number="1">
              <note><pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><tie type="start"/>
                <lyric number="1"><text>H&#7891;ng</text></lyric>
              </note>
              <note><pitch><step>C</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><tie type="stop"/>
              </note>
            </measure></part></score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        self.assertEqual(_add_tie_extenders(part, notes[0], 1), 0)
        self.assertEqual(notes[0].xpath("count(.//*[local-name()='extend'])"), 0.0)
        self.assertEqual(notes[1].xpath("count(./*[local-name()='lyric'])"), 0.0)

    def test_tie_extender_stops_before_a_new_syllable_in_same_verse(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1"><measure number="1">
              <note><pitch><step>F</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><tie type="start"/>
                <lyric number="1"><text>H&#7891;ng</text></lyric>
              </note>
              <note><pitch><step>F</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice>
                <tie type="stop"/><tie type="start"/>
                <lyric number="1"><text>&#226;n</text></lyric>
              </note>
              <note><pitch><step>F</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><tie type="stop"/>
              </note>
            </measure></part></score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        self.assertEqual(_add_tie_extenders(part, notes[0], 1), 0)
        self.assertEqual(notes[0].xpath("count(.//*[local-name()='extend'])"), 0.0)
        self.assertEqual(notes[2].xpath("count(./*[local-name()='lyric'])"), 0.0)

    def test_chained_tie_extender_uses_one_start_then_continue_and_stop(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1"><measure number="1">
              <note><pitch><step>G</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><tie type="start"/>
                <lyric number="1"><text>Ch&#250;a</text></lyric>
              </note>
              <note><pitch><step>G</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice>
                <tie type="stop"/><tie type="start"/>
              </note>
              <note><pitch><step>G</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><tie type="stop"/>
              </note>
            </measure></part></score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        self.assertEqual(_add_tie_extenders(part, notes[0], 1), 2)
        self.assertEqual(
            [notes[i].xpath("string(.//*[local-name()='extend']/@type)") for i in range(3)],
            ["start", "continue", "stop"],
        )
        # The middle tied note has no lyric text and must not become another
        # extender source merely because its tie also has type=start.
        self.assertEqual(_add_tie_extenders(part, notes[1], 1), 0)
        self.assertEqual(
            [notes[i].xpath("string(.//*[local-name()='extend']/@type)") for i in range(3)],
            ["start", "continue", "stop"],
        )


    def test_tie_postpass_only_processes_selected_staff_voice_track(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1"><measure number="1">
              <note><pitch><step>C</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><staff>1</staff>
                <tie type="start"/><lyric number="1"><text>H&#7891;ng</text></lyric>
              </note>
              <note><pitch><step>G</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>2</voice><staff>1</staff>
                <tie type="start"/><lyric number="1"><text>&#226;n</text></lyric>
              </note>
              <note><pitch><step>C</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>1</voice><staff>1</staff><tie type="stop"/>
              </note>
              <note><pitch><step>G</step><octave>4</octave></pitch>
                <duration>5040</duration><voice>2</voice><staff>1</staff><tie type="stop"/>
              </note>
            </measure></part></score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        notes = part.xpath(".//*[local-name()='note']")
        added = _add_tie_extenders_for_selected_tracks([(part, ("1", "1"), {0})], [1])
        self.assertEqual(added, 1)
        self.assertEqual(
            [notes[0].xpath("string(.//*[local-name()='extend']/@type)"),
             notes[2].xpath("string(.//*[local-name()='extend']/@type)")],
            ["start", "stop"],
        )
        # Voice 2 already has lyric text, but it was not the melody lane
        # selected by the alignment stage and must remain untouched.
        self.assertEqual(notes[1].xpath("count(.//*[local-name()='extend'])"), 0.0)
        self.assertEqual(notes[3].xpath("count(.//*[local-name()='lyric'])"), 0.0)


    def test_numbered_verse_marker_exits_chorus_mode_for_following_rows(self):
        row_offsets = {1: 1.4, 2: 3.2}
        verse, chorus_active = _resolve_lyric_verse(
            "ĐK. Chúa ơi! Chúa đưa con về",
            5.0,
            row_offsets,
            True,
            0,
            3,
        )
        self.assertEqual(verse, 4)
        self.assertTrue(chorus_active)

        verse, chorus_active = _resolve_lyric_verse(
            "1. Ngài đến bên tôi",
            1.4,
            row_offsets,
            chorus_active,
            0,
            3,
        )
        self.assertEqual(verse, 1)
        self.assertFalse(chorus_active)

        # Subsequent unnumbered lines must resume row-geometry matching,
        # rather than inheriting the stale chorus=4 state.
        verse, chorus_active = _resolve_lyric_verse(
            "cho tình tôi nguyên vẹn",
            1.45,
            row_offsets,
            chorus_active,
            1,
            2,
        )
        self.assertEqual(verse, 1)
        self.assertFalse(chorus_active)

    def test_chorus_marker_still_activates_chorus_until_numbered_verse(self):
        verse, chorus_active = _resolve_lyric_verse(
            "ĐK Chúa ơi tháng năm mong chờ",
            2.0,
            {},
            False,
            0,
            2,
        )
        self.assertEqual(verse, 4)
        self.assertTrue(chorus_active)
        verse, chorus_active = _resolve_lyric_verse(
            "tình yêu tô thắm niềm mơ",
            2.1,
            {},
            chorus_active,
            1,
            2,
        )
        self.assertEqual(verse, 4)
        self.assertTrue(chorus_active)


    def test_tie_postpass_only_starts_in_selected_measures_but_keeps_cross_system_ties(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1">
              <measure number="1">
                <note><pitch><step>C</step><octave>4</octave></pitch>
                  <duration>5040</duration><voice>1</voice><staff>1</staff>
                  <tie type="start"/><lyric number="1"><text>H&#7891;ng</text></lyric>
                </note>
              </measure>
              <measure number="2">
                <note><pitch><step>C</step><octave>4</octave></pitch>
                  <duration>5040</duration><voice>1</voice><staff>1</staff><tie type="stop"/>
                </note>
                <note><pitch><step>G</step><octave>4</octave></pitch>
                  <duration>5040</duration><voice>1</voice><staff>1</staff>
                  <tie type="start"/><lyric number="1"><text>&#226;n</text></lyric>
                </note>
                <note><pitch><step>G</step><octave>4</octave></pitch>
                  <duration>5040</duration><voice>1</voice><staff>1</staff><tie type="stop"/>
                </note>
              </measure>
            </part></score-partwise>"""
        )
        part = root.xpath("//*[local-name()='part']")[0]
        measures = part.xpath("./*[local-name()='measure']")
        notes = [measure.xpath(".//*[local-name()='note']") for measure in measures]
        # Only measure 1's lyric/tie start is selected. Its tied continuation
        # in measure 2 must still receive an extender, but a separate tie
        # beginning in unselected measure 2 must remain untouched.
        added = _add_tie_extenders_for_selected_tracks(
            [(part, ("1", "1"), {0})],
            [1],
        )
        self.assertEqual(added, 1)
        self.assertEqual(
            notes[0][0].xpath("string(.//*[local-name()='extend']/@type)"),
            "start",
        )
        self.assertEqual(
            notes[1][0].xpath("string(.//*[local-name()='extend']/@type)"),
            "stop",
        )
        self.assertEqual(notes[1][1].xpath("count(.//*[local-name()='extend'])"), 0.0)
        self.assertEqual(notes[1][2].xpath("count(.//*[local-name()='lyric'])"), 0.0)


    def test_standalone_chorus_marker_is_applied_only_to_rows_below_it(self):
        marker_y = [0.75]
        marker_index, chorus_active = _advance_chorus_state_before_row(
            0.40, marker_y, 0, False
        )
        self.assertEqual(marker_index, 0)
        self.assertFalse(chorus_active)

        marker_index, chorus_active = _advance_chorus_state_before_row(
            0.80, marker_y, marker_index, chorus_active
        )
        self.assertEqual(marker_index, 1)
        self.assertTrue(chorus_active)

    def test_recover_lyrics_from_source_handles_standalone_and_inline_chorus_markers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root_dir = Path(temporary)
            source_path = root_dir / "source.pdf"
            source_path.write_bytes(b"mock PDF; rendering is replaced below")
            omr_path = root_dir / "source_omr.json"
            musicxml_path = root_dir / "source.musicxml"
            output_path = root_dir / "output.musicxml"
            omr_path.write_text(
                json.dumps({
                    "pages": [{
                        "width": 1000,
                        "height": 1000,
                        "score": {"measures": [{"top": 0.1, "bottom": 0.9, "left": 0.05, "right": 0.95}]},
                    }]
                }),
                encoding="utf-8",
            )
            musicxml_path.write_text(
                """<score-partwise><part-list/><part id="P1"><measure number="1">
                  <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><staff>1</staff></note>
                  <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><staff>1</staff></note>
                  <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><staff>1</staff></note>
                  <note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><staff>1</staff></note>
                </measure></part></score-partwise>""",
                encoding="utf-8",
            )
            verse_line = {
                "text": "Ngài đến bên tôi",
                "y": 0.40,
                "confidence": 99.0,
                "words": [
                    {"text": "Ngài", "x": 0.20, "confidence": 99.0},
                    {"text": "đến", "x": 0.40, "confidence": 99.0},
                    {"text": "bên", "x": 0.60, "confidence": 99.0},
                    {"text": "tôi", "x": 0.80, "confidence": 99.0},
                ],
            }
            standalone_marker = {
                "text": "ĐK.",
                "y": 0.60,
                "confidence": 99.0,
                "words": [{"text": "ĐK.", "x": 0.05, "confidence": 99.0}],
            }
            chorus_line = {
                "text": "ĐK. Chúa ơi Chúa đưa",
                "y": 0.70,
                "confidence": 99.0,
                "words": [
                    {"text": "ĐK.", "x": 0.05, "confidence": 99.0},
                    {"text": "Chúa", "x": 0.20, "confidence": 99.0},
                    {"text": "ơi", "x": 0.40, "confidence": 99.0},
                    {"text": "Chúa", "x": 0.60, "confidence": 99.0},
                    {"text": "đưa", "x": 0.80, "confidence": 99.0},
                ],
            }

            def resolve_track(parts, score, offset, total_regions, system, typed_note_index=None):
                self.assertEqual(len(typed_note_index or {}), 4)
                part = parts[0]
                notes = part.xpath("./*[local-name()='measure']/*[local-name()='note']")
                return {
                    "status": "PASS",
                    "selected_part_index": 0,
                    "selected_staff": "1",
                    "selected_voice": "1",
                    "anchors_by_measure": {
                        0: [
                            {
                                "x": x,
                                "measure": 1,
                                "note": note,
                                "part": part,
                                "tie_continuation": False,
                            }
                            for x, note in zip((0.20, 0.40, 0.60, 0.80), notes)
                        ]
                    },
                }

            fake_image = SimpleNamespace(width=1000, height=1000)
            with (
                patch("lyrics_ocr._render_pages", return_value=[fake_image]),
                patch("lyrics_ocr._systems", return_value=[{"measure_indices": [0]}]),
                patch(
                    "lyrics_ocr._lyric_lanes_for_systems",
                    return_value=[{"top": 0, "bottom": 1000, "staff_bottom": 500, "spacing": 10}],
                ),
                patch(
                    "lyrics_ocr._ocr_lines",
                    return_value=[verse_line, standalone_marker, chorus_line],
                ),
                patch("lyrics_ocr._resolve_lyric_track_for_system", side_effect=resolve_track),
                patch("lyrics_ocr._source_metadata", return_value=(None, None)),
            ):
                report = recover_lyrics_from_source(
                    [source_path],
                    omr_path,
                    musicxml_path,
                    output_path,
                    min_confidence=42.0,
                )

            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["lyric_words_inserted"], 8)
            mapping_index = report["mapping_index"]
            self.assertEqual(mapping_index["kind"], "note_to_lyric")
            self.assertEqual(mapping_index["address"], "part_id/measure_index/note_index")
            self.assertEqual(mapping_index["mapping_count"], 8)
            self.assertEqual(
                [item["note_index"] for item in mapping_index["mappings"]],
                [1, 2, 3, 4, 1, 2, 3, 4],
            )
            self.assertEqual(
                [item["measure_index"] for item in mapping_index["mappings"]],
                [0] * 8,
            )
            self.assertEqual(
                [item["part_id"] for item in mapping_index["mappings"]],
                ["P1"] * 8,
            )
            self.assertEqual(
                [item["text"] for item in mapping_index["mappings"]],
                ["Ngài", "đến", "bên", "tôi", "Chúa", "ơi", "Chúa", "đưa"],
            )
            self.assertEqual(
                [item["lyric_number"] for item in mapping_index["mappings"]],
                [1, 1, 1, 1, 4, 4, 4, 4],
            )
            self.assertTrue(all(item["voice"] == "1" and item["staff"] == "1"
                                for item in mapping_index["mappings"]))
            self.assertTrue(all(item["note_index"] is not None
                                for item in mapping_index["mappings"]))
            self.assertEqual(mapping_index["mapping_validation_issues"], [])
            self.assertTrue(all(item["syllabic"] == "single"
                                for item in mapping_index["mappings"]))
            self.assertTrue(all(item["extend_type"] is None
                                for item in mapping_index["mappings"]))
            output_root = etree.parse(str(output_path)).getroot()
            lyrics = output_root.xpath("//*[local-name()='lyric']")
            by_verse = {}
            for node in lyrics:
                by_verse.setdefault(node.get("number"), []).append(
                    node.xpath("string(./*[local-name()='text'])")
                )
            self.assertEqual(
                by_verse,
                {
                    "1": ["Ngài", "đến", "bên", "tôi"],
                    "4": ["Chúa", "ơi", "Chúa", "đưa"],
                },
            )
    def test_lyric_anchor_uses_measure_order_not_display_measure_number(self):
        part = etree.fromstring(
            b"""<part id="P1">
              <measure number="4">
                <note><rest/><duration>4</duration><voice>1</voice><staff>1</staff></note>
              </measure>
              <measure number="9">
                <note><rest/><duration>4</duration><voice>1</voice><staff>1</staff></note>
                <note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration>
                  <voice>2</voice><staff>2</staff></note>
              </measure>
            </part>"""
        )
        note = part.xpath("./measure[2]/note[2]")[0]
        anchor = {"note": note, "measure": 9}
        result = _ensure_lyric_anchor_address(
            anchor, part=part, eligible_part_index=0
        )
        self.assertEqual(result["measure_number"], "9")
        self.assertEqual(result["measure_index"], 1)
        self.assertEqual(result["note_index"], 2)
        self.assertEqual(result["voice"], "2")
        self.assertEqual(result["staff"], "2")
        self.assertEqual(result["pitch"], {
            "step": "D", "alter": "0", "octave": "4",
        })


    def test_typed_music_model_note_mismatch_fails_closed_before_lyric_alignment(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1"><measure number="1">
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration>
                <voice>1</voice><staff>1</staff></note>
            </measure></part></score-partwise>"""
        )
        part = root.xpath("./part")[0]
        typed_index = _build_typed_note_index(root)
        raw_note = part.xpath("./measure/note")[0]
        raw_note.xpath("./pitch/step")[0].text = "D"
        with self.assertRaisesRegex(ValueError, "Typed Music Model/XML note mismatch"):
            _resolve_lyric_track_for_system(
                [part],
                {
                    "measures": [{"left": 0.1, "right": 0.9}],
                    "notes": [{
                        "measureIndex": 0, "staffIndex": 0,
                        "positionInMeasure": 0.2,
                        "clefBottomDiatonic": 28, "staffStep": 0,
                    }],
                },
                0, 1, {"measure_indices": [0]},
                typed_note_index=typed_index,
            )


if __name__ == "__main__":
    unittest.main()
