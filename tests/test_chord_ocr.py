import unittest

from lxml import etree

from chord_ocr import (
    add_harmony_to_measure, parse_chord_symbol, _measure_for_x,
    normalize_harmony_for_unicode_display, normalize_musicxml_chord_display,
    _chord_mapping_address, _typed_harmony_index, _validate_chord_mapping_index,
)


class ChordOcrTests(unittest.TestCase):
    def test_common_chord_symbols_are_parsed_conservatively(self):
        expected = {
            "Dm": ("D", 0, "minor"),
            "C": ("C", 0, "major"),
            "Bb": ("B", -1, "major"),
            "F": ("F", 0, "major"),
            "Am7": ("A", 0, "minor-seventh"),
            "Gm7": ("G", 0, "minor-seventh"),
            "Csus4": ("C", 0, "suspended-fourth"),
            "Dsus4": ("D", 0, "suspended-fourth"),
            "Bbmaj7": ("B", -1, "major-seventh"),
        }
        for symbol, (step, alter, kind) in expected.items():
            with self.subTest(symbol=symbol):
                result = parse_chord_symbol(symbol)
                self.assertIsNotNone(result)
                self.assertEqual(result["root_step"], step)
                self.assertEqual(result["root_alter"], alter)
                self.assertEqual(result["kind"], kind)

    def test_unicode_accidental_and_slash_bass_are_supported(self):
        result = parse_chord_symbol("B♭/F")
        self.assertIsNotNone(result)
        self.assertEqual(result["root_step"], "B")
        self.assertEqual(result["root_alter"], -1)
        self.assertEqual(result["bass_step"], "F")

    def test_unknown_or_lyric_text_is_not_guessed_as_chord(self):
        for value in ("Hồng", "ân", "Chúa", "Guitar", "Cmaj13#11"):
            with self.subTest(value=value):
                self.assertIsNone(parse_chord_symbol(value))

    def test_harmony_is_semantic_but_chord_label_uses_unicode_safe_direction_text(self):
        measure = etree.fromstring(
            b"""<measure number="1">
              <attributes><divisions>10080</divisions></attributes>
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>10080</duration></note>
            </measure>"""
        )
        chord = parse_chord_symbol("Bbmaj7")
        self.assertTrue(add_harmony_to_measure(measure, chord))
        children = [etree.QName(child).localname for child in measure]
        self.assertEqual(children, ["attributes", "direction", "harmony", "note"])
        harmony = measure.xpath("./harmony")[0]
        self.assertEqual(harmony.get("placement"), "above")
        self.assertEqual(harmony.get("print-object"), "no")
        self.assertIsNone(harmony.get("staff"))
        self.assertEqual(harmony.xpath("string(./root/root-step)"), "B")
        self.assertEqual(harmony.xpath("string(./root/root-alter)"), "-1")
        self.assertEqual(harmony.xpath("string(./kind)"), "major-seventh")
        self.assertEqual(harmony.xpath("string(./kind/@text)"), "Bbmaj7")
        self.assertEqual(
            measure.xpath("string(./direction/direction-type/words)"),
            "Bbmaj7",
        )
        words = measure.xpath("./direction/direction-type/words")[0]
        self.assertEqual(words.get("font-family"), "Noto Sans")
        self.assertEqual(words.get("font-size"), "18")
        self.assertFalse(add_harmony_to_measure(measure, chord))
        self.assertEqual(len(measure.xpath("./harmony")), 1)

    def test_existing_harmony_is_normalized_without_losing_its_semantic_root(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1">
              <measure number="1">
                <harmony><root><root-step>B</root-step><root-alter>-1</root-alter></root>
                  <kind text="Bbmaj7">major-seventh</kind></harmony>
                <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration></note>
              </measure>
            </part></score-partwise>"""
        )
        added = normalize_harmony_for_unicode_display(root)
        harmony = root.xpath("//*[local-name()='harmony']")[0]
        measure = root.xpath("//*[local-name()='measure']")[0]
        self.assertEqual(added, 1)
        self.assertEqual(harmony.get("print-object"), "no")
        self.assertEqual(harmony.xpath("string(./root/root-alter)"), "-1")
        self.assertEqual(harmony.xpath("string(./kind/@text)"), "Bbmaj7")
        self.assertEqual(
            measure.xpath("string(./direction/direction-type/words)"),
            "Bbmaj7",
        )
        self.assertEqual(normalize_harmony_for_unicode_display(root), 0)

    def test_uploaded_musicxml_chords_are_normalized_without_duplicate_labels(self):
        import tempfile
        from pathlib import Path

        xml = b"""<score-partwise><part-list/><part id="P1"><measure number="1">
          <harmony><root><root-step>B</root-step><root-alter>-1</root-alter></root>
            <kind text="Bbmaj7">major-seventh</kind></harmony>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "source.musicxml"
            target = Path(td) / "target.musicxml"
            source.write_bytes(xml)
            report = normalize_musicxml_chord_display(source, target)
            tree = etree.parse(str(target))
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["semantic_harmonies"], 1)
            self.assertEqual(report["visible_text_labels_added"], 1)
            self.assertEqual(len(tree.xpath("//*[local-name()='harmony']")), 1)
            self.assertEqual(len(tree.xpath("//*[local-name()='direction']")), 1)
            self.assertEqual(tree.xpath("string(//*[local-name()='direction']//*[local-name()='words'])"), "Bbmaj7")
            self.assertEqual(tree.xpath("string(//*[local-name()='harmony']/*[local-name()='kind']/@text)"), "Bbmaj7")
            again = Path(td) / "again.musicxml"
            report2 = normalize_musicxml_chord_display(target, again)
            self.assertEqual(report2["visible_text_labels_added"], 0)
            self.assertEqual(len(etree.parse(str(again)).xpath("//*[local-name()='direction']")), 1)

    def test_chord_x_maps_to_containing_measure(self):
        regions = [
            {"left": 0.05, "right": 0.30},
            {"left": 0.31, "right": 0.60},
            {"left": 0.61, "right": 0.95},
        ]
        index, distance = _measure_for_x(0.42, [0, 1, 2], regions)
        self.assertEqual(index, 1)
        self.assertEqual(distance, 0.0)
        index, distance = _measure_for_x(0.99, [0, 1, 2], regions)
        self.assertIsNone(index)
        self.assertGreater(distance, 0.025)


    def test_chord_mapping_address_uses_musicxml_measure_event_order(self):
        part = etree.fromstring(
            b"""<part id="P2"><measure number="12">
              <!-- comment is a retained non-musical node -->
              <attributes><divisions>4</divisions></attributes>
              <direction><direction-type><words>Am</words></direction-type></direction>
              <harmony><root><root-step>A</root-step></root><kind text="Am">minor</kind></harmony>
              <note><pitch><step>A</step><octave>3</octave></pitch><duration>4</duration></note>
            </measure></part>"""
        )
        measure = part.xpath("./measure")[0]
        harmony = measure.xpath("./harmony")[0]
        address = _chord_mapping_address(part, measure, harmony, 11, staff=1)
        self.assertEqual(address, {
            "part_id": "P2",
            "measure": "12",
            "measure_index": 11,
            "event_index": 3,
            "staff": 1,
            "address": "P2:11:3",
            "mapping_level": "measure",
        })


    def test_typed_music_model_validates_chord_mapping_semantics_and_address(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P1"><measure number="7">
              <!-- retained comment -->
              <attributes><divisions>4</divisions></attributes>
              <direction><direction-type><words>Bb/F</words></direction-type></direction>
              <harmony placement="above" print-object="no">
                <root><root-step>B</root-step><root-alter>-1</root-alter></root>
                <kind text="Bb/F">major</kind>
                <bass><bass-step>F</bass-step></bass>
              </harmony>
              <note><pitch><step>B</step><alter>-1</alter><octave>3</octave></pitch>
                <duration>4</duration></note>
            </measure></part></score-partwise>"""
        )
        typed = _typed_harmony_index(root)
        self.assertEqual(len(typed), 1)
        self.assertEqual(typed[("P1", 0, 3)].root_step, "B")
        mapping = {
            "part_id": "P1", "measure_index": 0, "event_index": 3,
            "root_step": "B", "root_alter": -1, "quality": "major",
            "bass_step": "F", "bass_alter": 0, "symbol": "Bb/F",
        }
        self.assertEqual(_validate_chord_mapping_index(root, [mapping]), [])
        mapping["root_step"] = "C"
        issues = _validate_chord_mapping_index(root, [mapping])
        self.assertEqual(len(issues), 1)
        self.assertEqual(
            issues[0]["code"], "CHORD_MAPPING_TYPED_HARMONY_MISMATCH"
        )
        self.assertEqual(issues[0]["event_index"], 3)

    def test_typed_harmony_index_keeps_measure_order_and_event_order(self):
        root = etree.fromstring(
            b"""<score-partwise><part-list/><part id="P2">
              <measure number="4"><note><rest/><duration>4</duration></note></measure>
              <measure number="9">
                <!-- comment counts as ordered XML event -->
                <attributes><divisions>4</divisions></attributes>
                <harmony><root><root-step>A</root-step></root>
                  <kind text="Am">minor</kind></harmony>
                <note><pitch><step>A</step><octave>3</octave></pitch><duration>4</duration></note>
              </measure>
            </part></score-partwise>"""
        )
        typed = _typed_harmony_index(root)
        self.assertIn(("P2", 1, 2), typed)
        self.assertNotIn(("P2", 1, 1), typed)


if __name__ == "__main__":
    unittest.main()
