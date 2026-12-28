import json
import tempfile
import unittest
from pathlib import Path

from lxml import etree

from musicxml_qa import validate_and_repair_musicxml
from chord_ocr import add_harmony_to_measure, parse_chord_symbol
from source_metadata import apply_source_metadata_to_musicxml
from scoreflow_spacing_optimizer import optimize_musicxml_layout


def _score(notes: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>10080</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      {notes}
    </measure>
  </part>
</score-partwise>
"""


def _eighth_notes(first_type: bool = False) -> str:
    result = []
    for index in range(8):
        note_type = "<type>eighth</type>" if index or first_type else ""
        result.append(
            f"""<note>
              <pitch><step>{'C' if index % 2 == 0 else 'D'}</step><octave>4</octave></pitch>
              <duration>5040</duration><voice>1</voice>{note_type}
            </note>"""
        )
    return "\n".join(result)


def _omr_system_map(path: Path, tops: list[float]) -> None:
    path.write_text(
        json.dumps({
            "pages": [{
                "width": 2000,
                "height": 3000,
                "score": {
                    "measures": [
                        {"left": 0.05 + index * 0.45, "right": 0.45 + index * 0.45, "top": top, "bottom": top + 0.05}
                        for index, top in enumerate(tops)
                    ]
                }
            }]
        }),
        encoding="utf-8",
    )


class MusicXmlQaTests(unittest.TestCase):
    def test_infers_exact_missing_type_without_changing_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            report_path = Path(tmp) / "qa.json"
            source.write_text(_score(_eighth_notes()), encoding="utf-8")

            report = validate_and_repair_musicxml(source, output, report_path)
            tree = etree.parse(str(output))
            first = tree.xpath("//*[local-name()='measure']/*[local-name()='note'][1]")

            self.assertEqual(first[0].xpath("string(*[local-name()='duration'])"), "5040")
            self.assertEqual(first[0].xpath("string(*[local-name()='type'])"), "eighth")
            self.assertEqual(report["summary"]["safe_repairs"], 1)
            self.assertTrue(report["summary"]["core_music_hash_preserved"])
            self.assertTrue(
                report["schema_validation"]["checked"],
                report["schema_validation"],
            )
            self.assertTrue(
                report["schema_validation"]["valid"],
                report["schema_validation"],
            )
            self.assertTrue(report["independent_parsers"]["partitura"]["parsed"])
            self.assertTrue(report["independent_parsers"]["music21"]["parsed"])
            self.assertEqual(report["status"], "PASS")
            self.assertTrue(report_path.is_file())

    def test_repairs_numeric_unknown_type_from_exact_duration_without_changing_duration(self):
        notes = _eighth_notes(first_type=True).replace(
            "<duration>5040</duration><voice>1</voice><type>eighth</type>",
            "<duration>5040</duration><voice>1</voice><type>2048</type>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(_score(notes), encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            first = tree.xpath("//*[local-name()='measure']/*[local-name()='note'][1]")[0]

            self.assertEqual(first.xpath("string(*[local-name()='duration'])"), "5040")
            self.assertEqual(first.xpath("string(*[local-name()='type'])"), "eighth")
            self.assertEqual(report["summary"]["unknown_note_types"], 1)
            self.assertEqual(report["summary"]["unknown_note_types_repaired"], 1)
            self.assertEqual(report["summary"]["safe_repairs"], 1)
            self.assertTrue(report["summary"]["core_music_hash_preserved"])
            self.assertFalse(any(
                item.get("code") == "unknown-note-type"
                for item in report["warnings"]
            ))
            self.assertEqual(report["status"], "PASS")

    def test_repairs_unknown_type_and_dots_from_exact_dotted_duration(self):
        notes = _eighth_notes(first_type=True).replace(
            "<duration>5040</duration><voice>1</voice><type>eighth</type>",
            "<duration>7560</duration><voice>1</voice><type>8192</type><dot/>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(_score(notes), encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            first = tree.xpath("//*[local-name()='measure']/*[local-name()='note'][1]")[0]

            self.assertEqual(first.xpath("string(*[local-name()='duration'])"), "7560")
            self.assertEqual(first.xpath("string(*[local-name()='type'])"), "eighth")
            self.assertEqual(len(first.xpath("./*[local-name()='dot']")), 1)
            self.assertEqual(report["summary"]["unknown_note_types_repaired"], 1)
            self.assertTrue(report["summary"]["core_music_hash_preserved"])

    def test_unknown_type_without_exact_duration_mapping_is_not_guessed(self):
        notes = _eighth_notes(first_type=True).replace(
            "<duration>5040</duration><voice>1</voice><type>eighth</type>",
            "<duration>3409</duration><voice>1</voice><type>2048</type>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(_score(notes), encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            first = tree.xpath("//*[local-name()='measure']/*[local-name()='note'][1]")[0]

            self.assertEqual(first.xpath("string(*[local-name()='duration'])"), "3409")
            self.assertEqual(first.xpath("string(*[local-name()='type'])"), "2048")
            self.assertEqual(report["summary"]["unknown_note_types_repaired"], 0)
            self.assertTrue(any(
                item.get("code") == "unknown-note-type"
                for item in report["warnings"]
            ))
            self.assertEqual(report["status"], "REVIEW")

    def test_unrepresentable_duration_is_reported_not_rounded(self):
        notes = _eighth_notes()
        notes = notes.replace("<duration>5040</duration>", "<duration>5040</duration>", 1)
        notes = notes.replace(
            "<duration>5040</duration><voice>1</voice><type>eighth</type>",
            "<duration>3409</duration><voice>1</voice>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(_score(notes), encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            untyped = tree.xpath(
                "//*[local-name()='note'][*[local-name()='duration']='3409']"
            )

            self.assertEqual(len(untyped), 1)
            self.assertEqual(untyped[0].xpath("string(*[local-name()='type'])"), "")
            self.assertTrue(
                any(
                    item.get("code") == "missing-type-not-safely-inferable"
                    for item in report["warnings"]
                )
            )

    def test_hidden_rest_is_preserved_as_timing_spacer(self):
        notes = _eighth_notes(first_type=True)
        hidden_rest = """
        <note print-object="no"><rest/><duration>2075</duration><voice>1</voice></note>
        """
        notes = notes.replace("</measure>", hidden_rest + "</measure>") if "</measure>" in notes else notes + hidden_rest
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(_score(notes), encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            hidden = tree.xpath(
                "//*[local-name()='note'][@print-object='no'][*[local-name()='rest']]"
            )

            self.assertEqual(len(hidden), 1)
            self.assertEqual(hidden[0].xpath("string(*[local-name()='duration'])"), "2075")
            self.assertEqual(report["summary"]["hidden_rests_missing_type"], 1)
            self.assertEqual(report["summary"]["unrepresentable_missing_type"], 1)
            self.assertEqual(report["status"], "REVIEW")
            self.assertTrue(any(
                item.get("code") == "hidden-rest-missing-type-not-safely-inferable"
                for item in report["warnings"]
            ))

    def test_hidden_rest_with_exact_duration_gets_type_without_becoming_visible(self):
        notes = _eighth_notes(first_type=True).rsplit("<note>", 1)[0]
        hidden = """<note print-object="no">
          <rest/><duration>5040</duration><voice>1</voice>
        </note>"""
        notes += hidden
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(_score(notes), encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            hidden_rest = tree.xpath(
                "//*[local-name()='note'][@print-object='no'][*[local-name()='rest']]"
            )[0]

            self.assertEqual(hidden_rest.xpath("string(*[local-name()='duration'])"), "5040")
            self.assertEqual(hidden_rest.xpath("string(*[local-name()='type'])"), "eighth")
            self.assertEqual(hidden_rest.get("print-object"), "no")
            self.assertEqual(report["summary"]["hidden_rests_missing_type"], 1)
            self.assertEqual(report["summary"]["safe_repairs"], 1)
            self.assertTrue(report["summary"]["core_music_hash_preserved"])

    def test_intentional_partial_measure_is_preserved_without_padding_rest(self):
        partial = """
        <note>
          <pitch><step>G</step><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
        </note>
        """
        score = _score(partial).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>2</beats><beat-type>4</beat-type>",
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(score, encoding="utf-8")

            report = validate_and_repair_musicxml(
                source,
                output,
                allowed_partial_measures=["1"],
            )
            tree = etree.parse(str(output))
            measure = tree.xpath("//*[local-name()='measure']")[0]
            notes = measure.xpath("./*[local-name()='note']")
            rests = measure.xpath("./*[local-name()='note'][*[local-name()='rest']]")

            self.assertEqual(measure.get("implicit"), "yes")
            self.assertEqual(measure.get("non-controlling"), "yes")
            self.assertEqual(len(notes), 1)
            self.assertEqual(len(rests), 0)
            self.assertEqual(report["summary"]["intentional_partial_measures"], 1)
            self.assertTrue(
                any(
                    item.get("code") == "intentional-partial-measure"
                    for item in report["warnings"]
                )
            )

    def test_adjacent_exact_fragments_merge_without_adding_rests(self):
        one_quarter = """
        <note>
          <pitch><step>C</step><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
        </note>
        """
        score = _score(one_quarter).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>2</beats><beat-type>4</beat-type>",
        )
        score = score.replace(
            "</measure>",
            "</measure><measure number='2'>" + one_quarter + "</measure>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(score, encoding="utf-8")

            omr_json = Path(tmp) / "input.omr.json"
            # Two adjacent source systems on the same page: the measure was
            # split at a line break, not two real bars in the same system.
            _omr_system_map(omr_json, [0.10, 0.25])
            report = validate_and_repair_musicxml(
                source,
                output,
                auto_merge_split_measures=True,
                omr_json_path=omr_json,
            )
            tree = etree.parse(str(output))
            measures = tree.xpath("//*[local-name()='measure']")
            notes = tree.xpath("//*[local-name()='measure']/*[local-name()='note']")
            rests = tree.xpath("//*[local-name()='measure']/*[local-name()='note'][*[local-name()='rest']]")

            self.assertEqual(len(measures), 1)
            self.assertEqual(len(notes), 2)
            self.assertEqual(len(rests), 0)
            self.assertEqual(report["summary"]["split_measure_merges"], 1)
            self.assertTrue(report["summary"]["core_music_hash_preserved"])
            self.assertEqual(report["status"], "PASS")

    def test_same_system_fragments_are_not_merged_automatically(self):
        one_quarter = """
        <note>
          <pitch><step>C</step><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
        </note>
        """
        score = _score(one_quarter).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>2</beats><beat-type>4</beat-type>",
        )
        score = score.replace(
            "</measure>",
            "</measure><measure number='2'>" + one_quarter + "</measure>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            omr_json = Path(tmp) / "input.omr.json"
            source.write_text(score, encoding="utf-8")
            _omr_system_map(omr_json, [0.10, 0.10])

            report = validate_and_repair_musicxml(
                source,
                output,
                auto_merge_split_measures=True,
                omr_json_path=omr_json,
            )
            tree = etree.parse(str(output))

            self.assertEqual(len(tree.xpath("//*[local-name()='measure']")), 2)
            self.assertEqual(report["summary"]["split_measure_merges"], 0)
            self.assertTrue(
                any(
                    item.get("code") == "possible-split-measure-pair"
                    and item.get("same_source_system") is True
                    and item.get("safe_to_merge") is False
                    for item in report["warnings"]
                )
            )

    def test_fragments_across_adjacent_source_systems_merge_without_rests(self):
        one_quarter = """
        <note>
          <pitch><step>C</step><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
        </note>
        """
        score = _score(one_quarter).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>2</beats><beat-type>4</beat-type>",
        )
        score = score.replace(
            "</measure>",
            "</measure><measure number='2'>" + one_quarter + "</measure>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            omr_json = Path(tmp) / "input.omr.json"
            source.write_text(score, encoding="utf-8")
            _omr_system_map(omr_json, [0.10, 0.25])

            report = validate_and_repair_musicxml(
                source,
                output,
                auto_merge_split_measures=True,
                omr_json_path=omr_json,
            )
            tree = etree.parse(str(output))
            measures = tree.xpath("//*[local-name()='measure']")
            notes = tree.xpath("//*[local-name()='measure']/*[local-name()='note']")
            rests = tree.xpath("//*[local-name()='measure']/*[local-name()='note'][*[local-name()='rest']]")

            self.assertEqual(len(measures), 1)
            self.assertEqual(len(notes), 2)
            self.assertEqual(len(rests), 0)
            self.assertEqual(report["summary"]["split_measure_merges"], 1)
            self.assertTrue(report["summary"]["core_music_hash_preserved"])
            self.assertEqual(report["status"], "PASS")

    def test_fragments_across_different_pages_are_not_merged(self):
        one_quarter = """
        <note>
          <pitch><step>C</step><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
        </note>
        """
        score = _score(one_quarter).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>2</beats><beat-type>4</beat-type>",
        )
        score = score.replace(
            "</measure>",
            "</measure><measure number='2'>" + one_quarter + "</measure>",
            1,
        )
        two_pages = {
            "pages": [
                {"score": {"measures": [{"top": 0.10, "bottom": 0.15}]}},
                {"score": {"measures": [{"top": 0.10, "bottom": 0.15}]}},
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            omr_json = Path(tmp) / "input.omr.json"
            source.write_text(score, encoding="utf-8")
            omr_json.write_text(json.dumps(two_pages), encoding="utf-8")

            report = validate_and_repair_musicxml(
                source,
                output,
                auto_merge_split_measures=True,
                omr_json_path=omr_json,
            )
            tree = etree.parse(str(output))

            self.assertEqual(len(tree.xpath("//*[local-name()='measure']")), 2)
            self.assertEqual(report["summary"]["split_measure_merges"], 0)

    def test_section_boundary_blocks_split_merge_and_keeps_partial_bars(self):
        one_quarter = """
        <note>
          <pitch><step>C</step><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
        </note>
        """
        score = _score(one_quarter).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>2</beats><beat-type>4</beat-type>",
        )
        score = score.replace(
            "</measure>",
            "</measure><measure number='2'>" + one_quarter + "</measure>",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(score, encoding="utf-8")

            omr_json = Path(tmp) / "input.omr.json"
            _omr_system_map(omr_json, [0.10, 0.10])
            report = validate_and_repair_musicxml(
                source,
                output,
                section_start_measures=["2"],
                auto_merge_split_measures=True,
                omr_json_path=omr_json,
            )
            tree = etree.parse(str(output))
            measures = tree.xpath("//*[local-name()='measure']")

            self.assertEqual(len(measures), 2)
            self.assertTrue(all(m.get("implicit") == "yes" for m in measures))
            self.assertEqual(report["summary"]["split_measure_merges"], 0)
            self.assertEqual(report["summary"]["intentional_partial_measures"], 2)

    def test_redundant_accidental_against_key_signature_is_flagged_not_removed(self):
        note = """
        <note>
          <pitch><step>B</step><alter>-1</alter><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
          <accidental>flat</accidental>
        </note>
        """
        score = _score(note).replace(
            "<fifths>0</fifths>",
            "<fifths>-1</fifths>",
        ).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>1</beats><beat-type>4</beat-type>",
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(score, encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            accidental = tree.xpath("string(//*[local-name()='note']/*[local-name()='accidental'])")

            self.assertEqual(accidental, "flat")
            self.assertEqual(report["summary"]["spurious_accidental_suspects"], 1)
            self.assertTrue(
                any(
                    item.get("code") == "redundant-accidental-in-key-signature"
                    for item in report["warnings"]
                )
            )

    def test_accidental_glyph_conflicting_with_pitch_alter_is_flagged(self):
        note = """
        <note>
          <pitch><step>B</step><alter>-1</alter><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
          <accidental>natural</accidental>
        </note>
        """
        score = _score(note).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>1</beats><beat-type>4</beat-type>",
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(score, encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            self.assertTrue(
                any(
                    item.get("code") == "accidental-alter-conflict"
                    for item in report["warnings"]
                )
            )


    def test_preexisting_implicit_measure_is_accepted_without_padding_rest(self):
        note = """
        <note>
          <pitch><step>C</step><octave>4</octave></pitch>
          <duration>10080</duration><voice>1</voice><type>quarter</type>
        </note>
        """
        score = _score(note).replace(
            '<measure number="1">',
            '<measure number="1" implicit="yes">',
        ).replace(
            "<beats>4</beats><beat-type>4</beat-type>",
            "<beats>2</beats><beat-type>4</beat-type>",
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.musicxml"
            output = Path(tmp) / "output.musicxml"
            source.write_text(score, encoding="utf-8")

            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            measure = tree.xpath("//*[local-name()='measure']")[0]

            self.assertEqual(measure.get("implicit"), "yes")
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 0)
            self.assertEqual(report["summary"]["intentional_partial_measures"], 1)
            self.assertFalse(
                any(item.get("code") == "underfull-measure" for item in report["warnings"])
            )
            self.assertEqual(report["status"], "PASS")


    def test_full_scoreflow_metadata_harmony_and_lyric_style_is_musicxml_xsd_valid(self):
        notes = []
        for index, step in enumerate(("C", "D", "E", "F")):
            lyric = (
                '<lyric number="1"><syllabic>single</syllabic><text>Con</text></lyric>'
                if index == 0 else ""
            )
            notes.append(
                f"""<note>
                  <pitch><step>{step}</step><octave>4</octave></pitch>
                  <duration>10080</duration><voice>1</voice><type>quarter</type>{lyric}
                </note>"""
            )
        source_score = _score("\n".join(notes)).replace(
            "<part-list>",
            "<identification><encoding><software>Existing OMR</software></encoding></identification><part-list>",
            1,
        )
        metadata = {
            "title": "Schema validation test",
            "composer": "Test Composer",
            "source_url": "https://example.com/score",
            "email": "test@example.com",
            "channels": [],
            "links": [],
            "other_text": [],
            "copyright_disclaimer": "Test metadata only",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.musicxml"
            metadata_xml = root / "metadata.musicxml"
            harmony_xml = root / "harmony.musicxml"
            optimized_xml = root / "optimized.musicxml"
            qa_xml = root / "qa.musicxml"
            source.write_text(source_score, encoding="utf-8")

            apply_source_metadata_to_musicxml(source, metadata_xml, metadata)
            harmony_tree = etree.parse(str(metadata_xml))
            measure = harmony_tree.xpath("//*[local-name()='measure']")[0]
            self.assertTrue(add_harmony_to_measure(measure, parse_chord_symbol("Dm")))
            harmony_tree.write(
                str(harmony_xml), encoding="UTF-8", xml_declaration=True, pretty_print=True
            )

            layout = optimize_musicxml_layout(
                harmony_xml,
                optimized_xml,
                systems_per_page=4,
                target_system_count=1,
                lyric_font_size_pt=14,
                lyric_font_family="Noto Sans Condensed",
            )
            self.assertEqual(layout["status"], "PASS")
            qa = validate_and_repair_musicxml(optimized_xml, qa_xml)
            self.assertTrue(qa["schema_validation"]["checked"], qa["schema_validation"])
            self.assertTrue(qa["schema_validation"]["valid"], qa["schema_validation"])
            self.assertEqual(qa["counts"]["errors"], 0, qa["warnings"])
            final = etree.parse(str(qa_xml))
            ident = final.xpath("//*[local-name()='identification']")[0]
            ident_names = [etree.QName(node).localname for node in ident]
            self.assertLess(ident_names.index("creator"), ident_names.index("encoding"))
            harmony = final.xpath("//*[local-name()='harmony']")[0]
            self.assertIsNone(harmony.get("staff"))
            lyric = final.xpath("//*[local-name()='lyric']")[0]
            self.assertNotIn("font-size", lyric.attrib)
            self.assertEqual(
                final.xpath("string(//*[local-name()='lyric-font']/@font-size)"), "14"
            )



    def test_event_signature_accepts_xml_comments_and_processing_instructions(self):
        from musicxml_qa import _event_signature, _parse_xml
        xml = b"""<?xml version="1.0"?>
        <score-partwise version="4.0">
          <!-- source comment -->
          <?score-editor source="test"?>
          <part-list/><part id="P1"><measure number="1">
            <!-- comment inside measure -->
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
          </measure></part>
        </score-partwise>"""
        signature = _event_signature(_parse_xml(xml).getroot())
        self.assertIsInstance(signature, str)
        self.assertTrue(signature)

if __name__ == "__main__":
    unittest.main()
