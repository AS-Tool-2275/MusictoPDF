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

    def test_does_not_create_phantom_staff_one_when_notes_use_staff_two(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef number="2"><sign>F</sign><line>4</line></clef></attributes>
          <note><pitch><step>C</step><octave>3</octave></pitch><duration>1</duration><staff>2</staff></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "staff_two_only.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["staff_count"], 1)
        self.assertEqual(report["staffs"][0]["staff"], 2)
        self.assertEqual(report["status"], "PASS")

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


    def test_two_sixteenth_notes_have_two_explicit_beam_levels(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>16th</type>
            <beam number="1">begin</beam><beam number="2">begin</beam></note>
          <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>16th</type>
            <beam number="1">end</beam><beam number="2">end</beam></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "two_sixteenths.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["beaming"]["beam_level_group_count"], 2)
        self.assertEqual(report["beaming"]["complete_beam_group_count"], 2)
        self.assertEqual(report["beaming"]["issues"], [])

    def test_unbeamed_isolated_sixteenth_is_advisory_not_an_error(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>16th</type></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "isolated_sixteenth.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["beaming"]["un_beamed_short_note_count"], 1)
        self.assertEqual(report["beaming"]["issues"], [])

    def test_malformed_beam_continuation_is_reviewed(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>16th</type>
            <beam number="1">continue</beam><beam number="2">continue</beam></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken_beam.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "REVIEW")
        self.assertIn("beam_continue_without_begin", [item["code"].replace("beaming_", "") for item in report["issues"]])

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

    def test_valid_tie_slur_and_tuplet_pairs_are_reported_without_edits(self):
        xml = """<score-partwise><part-list/><part id="P1">
          <measure number="1">
            <attributes><divisions>1</divisions><clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
              <voice>1</voice><staff>1</staff><tie type="start"/>
              <time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
              <notations><tied type="start"/><slur type="start" number="1"/><tuplet type="start" number="1"/></notations>
            </note>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
              <voice>1</voice><staff>1</staff><tie type="stop"/>
              <notations><tied type="stop"/><slur type="stop" number="1"/><tuplet type="stop" number="1"/></notations>
            </note>
          </measure>
        </part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "valid_relationships.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        relationships = report["notation_relationships"]
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(relationships["counts"]["tie"], 2)
        self.assertEqual(relationships["counts"]["tied"], 2)
        self.assertEqual(relationships["counts"]["slur"], 2)
        self.assertEqual(relationships["counts"]["tuplet"], 2)
        self.assertEqual(relationships["boundary_markers"], [])
        self.assertFalse(relationships["music_content_modified"])

    def test_unmatched_excerpt_boundaries_are_advisory_not_automatic_errors(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>G</step><octave>4</octave></pitch><duration>1</duration>
            <tie type="stop"/><notations><slur type="start" number="2"/></notations>
          </note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "excerpt_relationships.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "PASS")
        codes = {item["code"] for item in report["notation_relationships"]["boundary_markers"]}
        self.assertIn("tie_stop_without_visible_start", codes)
        self.assertIn("slur_start_without_visible_stop", codes)

    def test_invalid_tuplet_ratio_and_notation_type_are_reviewed_without_repair(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration>
            <time-modification><actual-notes>0</actual-notes><normal-notes>2</normal-notes></time-modification>
            <notations><slur type="middle" number="1"/></notations>
          </note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid_relationships.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "REVIEW")
        codes = {item["code"] for item in report["notation_relationships"]["issues"]}
        self.assertIn("invalid_time_modification_ratio", codes)
        self.assertIn("invalid_slur_type", codes)
        self.assertFalse(report["notation_relationships"]["music_content_modified"])

    def test_tie_pairing_keeps_repeat_applicability_separate(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><clef><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
            <tie type="start" time-only="1"/></note>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
            <tie type="stop" time-only="2"/></note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "time_only_ties.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "PASS")
        codes = [item["code"] for item in report["notation_relationships"]["boundary_markers"]]
        self.assertIn("tie_stop_without_visible_start", codes)
        self.assertIn("tie_start_without_visible_stop", codes)

    def test_cross_staff_slur_endpoints_are_paired_in_musical_not_xml_order(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><divisions>1</divisions>
            <clef number="1"><sign>G</sign><line>2</line></clef>
            <clef number="2"><sign>F</sign><line>4</line></clef>
          </attributes>
          <forward><duration>3</duration></forward>
          <note><pitch><step>G</step><octave>4</octave></pitch>
            <duration>1</duration><voice>1</voice><staff>1</staff>
            <notations><slur type="stop" number="2"/></notations>
          </note>
          <backup><duration>4</duration></backup>
          <note><pitch><step>C</step><octave>4</octave></pitch>
            <duration>1</duration><voice>1</voice><staff>2</staff>
            <notations><slur type="start" number="2"/></notations>
          </note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cross_staff_slur.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        relationships = report["notation_relationships"]
        self.assertEqual(relationships["counts"]["slur"], 2)
        self.assertEqual(relationships["boundary_markers"], [])
        self.assertFalse(relationships["music_content_modified"])


    def test_musicxml_number_level_can_be_reused_for_crossing_score_order_slurs(self):
        # MusicXML 4.0 number-level example: three slurs may share number=1
        # because their endpoint pairs do not overlap in document order, even
        # though they overlap in musical score order.
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><divisions>1</divisions>
            <clef number="1"><sign>G</sign><line>2</line></clef>
            <clef number="2"><sign>F</sign><line>4</line></clef>
          </attributes>
          <forward><duration>2</duration></forward>
          <note><pitch><step>G</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>1</staff>
            <notations><slur type="start" number="1"/></notations>
          </note>
          <note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>1</staff>
            <notations><slur type="stop" number="1"/></notations>
          </note>
          <note><pitch><step>B</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>1</staff>
            <notations><slur type="stop" number="1"/></notations>
          </note>
          <backup><duration>5</duration></backup>
          <forward><duration>1</duration></forward>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>2</staff>
            <notations><slur type="start" number="1"/></notations>
          </note>
          <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>2</staff>
            <notations><slur type="start" number="1"/></notations>
          </note>
          <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>2</staff>
            <notations><slur type="stop" number="1"/></notations>
          </note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "number_level_reuse.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        relationships = report["notation_relationships"]
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(relationships["counts"]["slur"], 6)
        self.assertEqual(len(relationships["slur_pairings"]), 3)
        self.assertEqual(
            [(p["start"]["cursor_position"], p["stop"]["cursor_position"])
             for p in relationships["slur_pairings"]],
            [(2, 3), (1, 4), (2, 3)],
        )
        self.assertEqual(
            [p["xml_order_reversed"] for p in relationships["slur_pairings"]],
            [False, True, False],
        )
        self.assertEqual(relationships["boundary_markers"], [])
        self.assertFalse(relationships["music_content_modified"])



    def test_playback_and_engraved_ties_can_cross_staff_within_same_voice(self):
        xml = """<score-partwise><part-list/><part id="P1"><measure number="1">
          <attributes><divisions>1</divisions>
            <clef number="1"><sign>G</sign><line>2</line></clef>
            <clef number="2"><sign>F</sign><line>4</line></clef>
          </attributes>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>1</staff><tie type="start"/>
            <notations><tied type="start" number="1"/></notations>
          </note>
          <backup><duration>1</duration></backup>
          <forward><duration>1</duration></forward>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
            <voice>1</voice><staff>2</staff><tie type="stop"/>
            <notations><tied type="stop" number="1"/></notations>
          </note>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cross_staff_tie.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        relationships = report["notation_relationships"]
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(relationships["counts"]["tie"], 2)
        self.assertEqual(relationships["counts"]["tied"], 2)
        self.assertEqual(relationships["boundary_markers"], [])
        self.assertFalse(relationships["music_content_modified"])



    def test_theory_qa_ignores_comments_and_processing_instructions(self):
        xml = """<?xml version="1.0"?>
        <score-partwise><part-list/>
          <!-- comment between header and part -->
          <?score-editor source="test"?>
          <part id="P1"><measure number="1">
            <!-- comment before attributes -->
            <attributes><clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
          </measure></part>
        </score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "comments_theory.musicxml"
            path.write_text(xml, encoding="utf-8")
            report = analyze_musicxml_theory(path)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["notation_relationships"]["issues"], [])

if __name__ == "__main__":
    unittest.main()
