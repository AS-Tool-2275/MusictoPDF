import tempfile
import unittest
from pathlib import Path

from musicxml_theory_qa import analyze_musicxml_theory


class MusicXmlTheoryQaTests(unittest.TestCase):
    def test_analyzes_treble_and_bass_staff_independently(self):
        xml = b"""<score-partwise>
          <part-list/><part id="P1">
            <measure number="1">
              <attributes>
                <divisions>1</divisions>
                <key><fifths>2</fifths><mode>major</mode></key>
                <time><beats>4</beats><beat-type>4</beat-type></time>
                <clef number="1"><sign>G</sign><line>2</line></clef>
                <clef number="2"><sign>F</sign><line>4</line></clef>
              </attributes>
              <note><pitch><step>F</step><octave>5</octave></pitch><duration>1</duration><staff>1</staff></note>
              <note><pitch><step>G</step><octave>2</octave></pitch><duration>1</duration><staff>2</staff></note>
            </measure>
          </part>
        </score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "two_staff.musicxml"
            path.write_bytes(xml)
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["staff_count"], 2)
        first, second = report["staffs"]
        self.assertEqual(first["clef"], {"sign": "G", "line": 2, "octave_change": 0})
        self.assertEqual(second["clef"], {"sign": "F", "line": 4, "octave_change": 0})
        self.assertEqual(first["meter"], "4/4")
        self.assertEqual(second["key_signature_alterations"], {"F": 1, "C": 1})

    def test_supports_staff_specific_keys_and_additive_meter(self):
        xml = b"""<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes>
            <key number="1"><fifths>2</fifths></key>
            <key number="2"><fifths>-1</fifths></key>
            <time number="1"><beats>3+2</beats><beat-type>8</beat-type></time>
            <time number="2"><beats>6</beats><beat-type>8</beat-type></time>
            <clef number="1"><sign>G</sign><line>2</line></clef>
            <clef number="2"><sign>F</sign><line>4</line></clef>
          </attributes>
          <note><pitch><step>F</step><octave>5</octave></pitch><duration>1</duration><staff>1</staff></note>
          <note><pitch><step>B</step><octave>2</octave></pitch><duration>1</duration><staff>2</staff></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "staff_keys.musicxml"
            path.write_bytes(xml)
            report = analyze_musicxml_theory(path)
        first, second = report["staffs"]
        self.assertEqual(first["key_signature_alterations"], {"F": 1, "C": 1})
        self.assertEqual(second["key_signature_alterations"], {"B": -1})
        self.assertEqual(first["meter"], "3+2/8")
        self.assertEqual(second["meter"], "6/8")

    def test_flags_missing_clef_on_a_used_staff(self):
        xml = b"""<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef number="1"><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><staff>2</staff></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing_clef.musicxml"
            path.write_bytes(xml)
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "REVIEW")
        self.assertIn("missing_staff_clef", [item["code"] for item in report["issues"]])


    def test_repeat_barline_and_alternate_endings_are_reported(self):
        xml = """<score-partwise><part-list/><part id="P1">
          <measure number="1"><attributes><clef><sign>G</sign><line>2</line></clef></attributes>
            <barline location="left"><repeat direction="forward"/></barline>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
          </measure>
          <measure number="2"><barline location="right"><ending number="1" type="start"/><repeat direction="backward" times="2"/></barline></measure>
          <measure number="3"><barline location="left"><ending number="1" type="stop"/></barline></measure>
        </part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "repeat.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["repeat_notation"]["barline_repeat_count"], 2)
        self.assertEqual(report["repeat_notation"]["ending_count"], 2)
        self.assertEqual(report["repeat_notation"]["barline_repeats"][0]["direction"], "forward")

if __name__ == "__main__":
    unittest.main()
