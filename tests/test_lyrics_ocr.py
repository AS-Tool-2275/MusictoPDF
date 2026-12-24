import tempfile
import unittest
import unicodedata
from pathlib import Path

import pymupdf as fitz
from lxml import etree

from lyrics_ocr import (
    _add_identification,
    _add_spatial_lyric_extenders,
    _has_rest_between,
    _is_chord_line,
    _is_lyric_line,
    _source_metadata,
    _align_words_to_anchors,
    _is_plausible_vietnamese_syllable,
    _expand_vietnamese_ocr_word,
    _append_lyric,
    _has_unmatched_lyric_between,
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

    def test_melisma_does_not_cross_a_voice_change(self):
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
        self.assertTrue(_has_rest_between(part, notes[0], notes[2]))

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


if __name__ == "__main__":
    unittest.main()
