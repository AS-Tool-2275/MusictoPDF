import tempfile
import unittest
from pathlib import Path

from scoreflow_spacing_optimizer import _choose_phrase_aware_system_breaks
from lxml import etree

from scoreflow_manual_merge import apply_manual_measure_merges
from scoreflow_spacing_optimizer import optimize_musicxml_layout, apply_lyric_typography, normalize_section_lyric_numbers, _harmony_text, _font, _text_width_mm, _system_distance_for_verses, _pack_systems_by_vertical_budget, _lowest_note_y_tenths, _font_vertical_metrics, _lyric_vertical_metrics, _lyric_row_width, CHORD_CLEARANCE_BEFORE_NEXT_SYSTEM_MM, MIN_LYRIC_WORD_GAP_MM, MIN_LYRIC_STAFF_CLEARANCE_PT


XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>2</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>Con</text></lyric></note>
    </measure>
    <measure number="2">
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>đi</text></lyric></note>
    </measure>
    <measure number="3">
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><lyric number="1"><syllabic>single</syllabic><text>về</text></lyric></note>
    </measure>
    <measure number="4">
      <note><rest/><duration>8</duration><voice>1</voice><type>half</type></note>
    </measure>
  </part>
</score-partwise>
"""


class ScoreFlowV2LayoutTests(unittest.TestCase):
    def test_v1_global_dp_selects_system_count_without_precomputed_group_count(self):
        starts = _choose_phrase_aware_system_breaks([90.0] * 5, 200.0)
        self.assertEqual(starts, [0, 2, 3])
        self.assertEqual(len(starts), 3)

    def test_v1_global_dp_respects_phrase_boundary_penalties(self):
        neutral = _choose_phrase_aware_system_breaks(
            [80.0] * 5, 200.0, boundary_penalties=[0.0] * 5
        )
        avoid_break_after_second = _choose_phrase_aware_system_breaks(
            [80.0] * 5, 200.0, boundary_penalties=[0.0, 10.0, 0.0, 0.0, 0.0]
        )
        self.assertEqual(neutral, [0, 2, 4])
        self.assertNotEqual(avoid_break_after_second, neutral)

    def test_vertical_page_packing_uses_actual_font_metrics_for_one_to_four_verses(self):
        for font_size in (14.0, 16.0, 20.0, 32.95):
            font_metrics = _font_vertical_metrics(None, font_size)
            line_height = font_metrics["line_height_pt"]
            for verse_rows in (0, 1, 2, 3, 4):
                with self.subTest(font_size=font_size, verse_rows=verse_rows):
                    metrics = _lyric_vertical_metrics(
                        verse_rows,
                        font_size,
                        font_line_height_pt=line_height,
                    )
                    if verse_rows == 0:
                        self.assertEqual(metrics["lyric_block_height_pt"], 0.0)
                        self.assertEqual(metrics["baseline_render_correction_pt"], 0.0)
                    else:
                        expected_block = verse_rows * line_height + (verse_rows - 1) * 6.0
                        self.assertAlmostEqual(
                            metrics["lyric_block_height_pt"],
                            expected_block,
                            delta=0.02,
                        )
                        self.assertAlmostEqual(
                            metrics["baseline_render_correction_pt"],
                            line_height * 0.36,
                            delta=0.02,
                        )
                        self.assertGreater(metrics["terminal_height_mm"], metrics["staff_height_mm"])
                    self.assertGreater(metrics["system_pitch_mm"], metrics["staff_height_mm"])

    def test_manual_merge_only_merges_explicit_exact_underfull_pair(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            source.write_text(XML, encoding="utf-8")
            report = apply_manual_measure_merges(source, output, [(1, 2)])
            tree = etree.parse(str(output))
            measures = tree.xpath("//*[local-name()='part']/*[local-name()='measure']")
            self.assertEqual(len(measures), 3)
            self.assertEqual(report["summary"]["merged"], 1)
            self.assertTrue(report["music_event_hash_preserved"])
            self.assertEqual(report["music_events_added"], 0)
            self.assertEqual(report["music_events_deleted"], 0)
            self.assertEqual(len(tree.xpath("//*[local-name()='note']")), 4)

    def test_manual_merge_rejects_full_measure_pair(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            source.write_text(XML, encoding="utf-8")
            report = apply_manual_measure_merges(source, output, [(2, 3)])
            self.assertEqual(report["summary"]["merged"], 0)
            self.assertGreater(report["summary"]["rejected"], 0)
            self.assertEqual(report["events_before"], report["events_after"])

    def test_manual_merge_rejects_section_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            source.write_text(XML, encoding="utf-8")
            report = apply_manual_measure_merges(
                source, output, [(1, 2)], section_start_measures=[2]
            )
            self.assertEqual(report["summary"]["merged"], 0)
            self.assertEqual(report["rejected_pairs"][0]["reason"], "section_boundary_or_declared_partial")

    def test_manual_merge_preserves_ties_and_melisma_extenders(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            score = XML.replace(
                "<duration>4</duration><voice>1</voice><type>quarter</type><lyric number=\"1\"><syllabic>single</syllabic><text>Con</text></lyric>",
                "<duration>4</duration><tie type=\"start\"/><voice>1</voice><type>quarter</type><notations><tied type=\"start\"/></notations><lyric number=\"1\"><syllabic>single</syllabic><text>Con</text><extend type=\"start\"/></lyric>",
                1,
            ).replace(
                "<duration>4</duration><voice>1</voice><type>quarter</type><lyric number=\"1\"><syllabic>single</syllabic><text>đi</text></lyric>",
                "<duration>4</duration><tie type=\"stop\"/><voice>1</voice><type>quarter</type><notations><tied type=\"stop\"/></notations><lyric number=\"1\"><syllabic>single</syllabic><text>đi</text><extend type=\"stop\"/></lyric>",
                1,
            )
            source.write_text(score, encoding="utf-8")
            report = apply_manual_measure_merges(source, output, [(1, 2)])
            tree = etree.parse(str(output))
            self.assertEqual(report["summary"]["merged"], 1)
            self.assertTrue(report["music_event_hash_preserved"])
            self.assertEqual(len(tree.xpath("//*[local-name()='tie']")), 2)
            self.assertEqual(len(tree.xpath("//*[local-name()='extend']")), 2)
            self.assertEqual(len(tree.xpath("//*[local-name()='tied']")), 2)

    def test_manual_merge_rejects_second_fragment_with_time_change(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            score = XML.replace(
                '<measure number="2">',
                '<measure number="2"><attributes><time><beats>3</beats><beat-type>4</beat-type></time></attributes>',
                1,
            )
            source.write_text(score, encoding="utf-8")
            report = apply_manual_measure_merges(source, output, [(1, 2)])
            self.assertEqual(report["summary"]["merged"], 0)
            self.assertGreater(report["summary"]["rejected"], 0)
            self.assertEqual(report["events_before"], report["events_after"])

    def test_optimizer_applies_same_encoded_breaks_to_every_part(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            out = Path(td) / "out.musicxml"
            second_part = XML.split('<part id="P1">', 1)[1].split("</part>", 1)[0]
            multi = XML.replace(
                "</part-list>",
                '<score-part id="P2"><part-name>Second voice</part-name></score-part></part-list>',
                1,
            ).replace(
                "</score-partwise>",
                '<part id="P2">' + second_part + "</part></score-partwise>",
                1,
            )
            source.write_text(multi, encoding="utf-8")
            report = optimize_musicxml_layout(
                source, out, systems_per_page=1, target_system_count=2
            )
            tree = etree.parse(str(out))
            parts = tree.xpath("//*[local-name()='part']")
            self.assertEqual(len(parts), 2)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["systems_per_page_actual"], [1, 1])
            for part in parts:
                measures = part.xpath("./*[local-name()='measure']")
                breaks = measures[2].xpath("./*[local-name()='print']")
                self.assertEqual(len(breaks), 1)
                self.assertEqual(breaks[0].get("new-system"), "yes")
                self.assertEqual(breaks[0].get("new-page"), "yes")

    def test_optimizer_reflows_without_adding_or_removing_events(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            source.write_text(XML, encoding="utf-8")
            report = optimize_musicxml_layout(
                source, output, page_width_mm=406.4, page_height_mm=228.6,
                systems_per_page=1, target_system_count=2,
                lyric_font_size_pt=14.0,
            )
            tree = etree.parse(str(output))
            measures = tree.xpath("//*[local-name()='part']/*[local-name()='measure']")
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["system_count"], 2)
            self.assertEqual(report["music_content_hash_before"], report["music_content_hash_after"])
            self.assertEqual(len(tree.xpath("//*[local-name()='note']")), 4)
            self.assertEqual(len(tree.xpath("//*[local-name()='measure']")), 4)
            self.assertEqual(
                tree.xpath("string((//*[local-name()='lyric-font'])[1]/@font-size)"), "14"
            )
            for lyric in tree.xpath("//*[local-name()='lyric']"):
                self.assertNotIn("font-size", lyric.attrib)
                self.assertNotIn("font-family", lyric.attrib)
                self.assertNotIn("font-weight", lyric.attrib)
            second_print = measures[2].xpath("./*[local-name()='print']")
            self.assertEqual(len(second_print), 1)
            self.assertEqual(second_print[0].get("new-system"), "yes")
            self.assertEqual(second_print[0].get("new-page"), "yes")

    def test_lyric_row_width_reserves_readable_space_between_words(self):
        font = _font(None, 32.95)
        words = [("người", "single"), ("gieo", "single"), ("rắc", "single")]
        measured = _lyric_row_width(words, 32.95, font)
        glyphs = sum(_text_width_mm(word, 32.95, font) for word, _ in words)
        self.assertAlmostEqual(measured - glyphs, 2 * MIN_LYRIC_WORD_GAP_MM, delta=0.02)
        self.assertEqual(MIN_LYRIC_WORD_GAP_MM, 3.0)

    def test_next_system_chord_lane_has_thirty_mm_clearance(self):
        self.assertEqual(CHORD_CLEARANCE_BEFORE_NEXT_SYSTEM_MM, 30.0)

    def test_vertical_distance_scales_with_lyric_verse_rows(self):
        one_verse = _system_distance_for_verses(1, 32.95)
        three_verses = _system_distance_for_verses(3, 32.95)
        self.assertGreater(three_verses, one_verse)
        self.assertLess(one_verse, 45.0)
        self.assertLessEqual(three_verses, 90.0)
        self.assertGreater(three_verses - one_verse, 3.0)

    def test_vertical_page_packing_avoids_orphan_last_system_when_safe(self):
        breaks, distribution, _ = _pack_systems_by_vertical_budget(
            [58.0, 58.0, 58.0, 58.0],
            page_height_mm=228.6, margin_mm=6.35, max_systems_per_page=4,
        )
        self.assertEqual(breaks, [2])
        self.assertEqual(distribution, [2, 2])

    def test_low_a3_is_detected_below_treble_staff(self):
        root = etree.fromstring(
            XML.replace(
                "<step>C</step><octave>4</octave>",
                "<step>A</step><octave>3</octave>",
                1,
            ).encode("utf-8")
        )
        part = root.xpath("//*[local-name()='part']")[0]
        measures = part.xpath("./*[local-name()='measure']")
        self.assertEqual(_lowest_note_y_tenths(measures, 0, 1), -60.0)

    def test_auto_fit_selects_largest_size_with_fewest_pages(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "input.musicxml"
            output = Path(td) / "selected.musicxml"
            source.write_text(XML, encoding="utf-8")
            def fake_core(input_path, output_path, **kwargs):
                size = float(kwargs["lyric_font_size_pt"])
                Path(output_path).write_text(f"selected={size}", encoding="utf-8")
                count = 3 if size > 30.0 else 2
                return {
                    "status": "PASS",
                    "lyric_font_size_pt": size,
                    "systems_per_page_actual": [4, 4, 1][:count],
                    "output_file": Path(output_path).name,
                }
            with patch("scoreflow_spacing_optimizer._optimize_musicxml_layout_once", side_effect=fake_core):
                report = optimize_musicxml_layout(
                    source, output, lyric_font_size_pt=32.95,
                    minimum_lyric_font_size_pt=32.95 * 0.85,
                    auto_fit_lyric_size=True,
                )
            self.assertEqual(report["auto_fit_selected_page_count"], 2)
            self.assertLessEqual(report["lyric_font_size_pt"], 30.0)
            self.assertGreaterEqual(report["lyric_scale_percent"], 85.0)
            self.assertLessEqual(report["lyric_scale_percent"], 100.0)
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                f"selected={report['lyric_font_size_pt']}",
            )

    def test_vertical_page_packing_moves_dense_systems_to_balance_pages(self):
        breaks, distribution, budget = _pack_systems_by_vertical_budget(
            [58.0, 58.0, 58.0, 58.0, 36.0, 36.0, 36.0],
            page_height_mm=228.6, margin_mm=6.35, max_systems_per_page=4,
        )
        self.assertEqual(breaks, [3])
        self.assertEqual(distribution, [3, 4])
        self.assertGreaterEqual(budget, 199.0)

    def test_optimizer_writes_compact_distance_for_single_verse_system(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            score = XML.replace(
                "<text>Con</text>",
                "<text>Con</text></lyric><lyric number=\"2\"><syllabic>single</syllabic><text>Gọi</text></lyric><lyric number=\"3\"><syllabic>single</syllabic><text>Đường</text>",
                1,
            )
            score = score.replace(
                "<text>đi</text>",
                "<text>đi</text></lyric><lyric number=\"2\"><syllabic>single</syllabic><text>theo</text></lyric><lyric number=\"3\"><syllabic>single</syllabic><text>khó</text>",
                1,
            )
            source.write_text(score, encoding="utf-8")
            report = optimize_musicxml_layout(
                source,
                output,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=1,
                target_system_count=2,
                lyric_font_size_pt=32.95,
            )
            self.assertEqual(report["status"], "PASS")
            distances = report["system_distance_mm_by_system"]
            self.assertEqual(len(distances), 2)
            self.assertGreater(
                distances[0]["system_distance_mm"],
                distances[1]["system_distance_mm"],
            )
            tree = etree.parse(str(output))
            measures = tree.xpath("//*[local-name()='part']/*[local-name()='measure']")
            first_system_layout = measures[0].xpath("./*[local-name()='print']/*[local-name()='system-layout']/*[local-name()='system-distance']")
            second_start = int(report["system_starts_1based"][1]) - 1
            second_system_layout = measures[second_start].xpath("./*[local-name()='print']/*[local-name()='system-layout']/*[local-name()='system-distance']")
            self.assertEqual(len(first_system_layout), 1)
            self.assertEqual(len(second_system_layout), 1)
            # MusicXML system-distance on system N describes the gap after
            # system N-1; it is therefore the preceding plan's value.
            expected_second_distance_tenths = (
                distances[0]["system_distance_mm"] * 40.0 / 7.0
            )
            self.assertAlmostEqual(
                float(second_system_layout[0].text),
                expected_second_distance_tenths,
                delta=1.0,
            )
            self.assertNotAlmostEqual(
                float(second_system_layout[0].text),
                distances[1]["system_distance_mm"] * 40.0 / 7.0,
                delta=1.0,
            )

            default_distance = float(tree.xpath(
                "string((//*[local-name()='defaults']/*[local-name()='system-layout']/*[local-name()='system-distance'])[1])"
            ))
            scaling_mm = float(tree.xpath("string((//*[local-name()='scaling']/*[local-name()='millimeters'])[1])"))
            scaling_tenths = float(tree.xpath("string((//*[local-name()='scaling']/*[local-name()='tenths'])[1])"))
            default_distance_mm = default_distance / (scaling_tenths / scaling_mm)
            self.assertAlmostEqual(
                default_distance_mm,
                min(item["system_distance_mm"] for item in distances),
                delta=0.15,
            )
            self.assertAlmostEqual(
                distances[0]["terminal_height_mm"]
                - distances[0]["staff_height_mm"],
                (
                    distances[0]["baseline_render_correction_pt"]
                    + distances[0]["clearance_below_lowest_note_pt"]
                    + distances[0]["lyric_block_height_pt"]
                ) * 25.4 / 72.0,
                delta=0.02,
            )
            self.assertAlmostEqual(
                distances[0]["system_pitch_mm"],
                distances[0]["staff_height_mm"] + distances[0]["system_distance_mm"],
                delta=0.02,
            )
            positions = report["lyric_vertical_positioning"]
            self.assertGreater(
                positions[0]["baseline_render_correction_tenths"], 0
            )
            self.assertGreater(
                positions[0]["row_pitch_renderer_correction"], 1.0
            )

    def test_source_typography_profile_increases_lyrics_without_moving_system_breaks(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            score = XML.replace(
                "<measure number=\"2\">",
                "<measure number=\"2\"><print new-page=\"yes\"/>",
            ).replace(
                '<lyric number="1"><syllabic>single</syllabic><text>Con</text></lyric>',
                '<lyric number="1"><syllabic>single</syllabic><text>Con</text></lyric>'
                '<lyric number="2"><syllabic>single</syllabic><text>Gọi</text></lyric>'
                '<lyric number="3"><syllabic>single</syllabic><text>Đường</text></lyric>',
                1,
            )
            source.write_text(score, encoding="utf-8")
            before = etree.parse(str(source))
            before_breaks = [
                (m.get("number"), m.xpath("string(./*[local-name()='print']/@new-system)"),
                 m.xpath("string(./*[local-name()='print']/@new-page)"))
                for m in before.xpath("//*[local-name()='measure']")
            ]

            report = apply_lyric_typography(
                source,
                output,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                system_distance_mm=52.0,
                lyric_font_size_pt=40.0,
                lyric_font_family="Noto Sans Condensed",
            )
            tree = etree.parse(str(output))
            lyrics = tree.xpath("//*[local-name()='lyric']")
            lyric_font = tree.xpath("//*[local-name()='lyric-font']")[0]
            after_breaks = [
                (m.get("number"), m.xpath("string(./*[local-name()='print']/@new-system)"),
                 m.xpath("string(./*[local-name()='print']/@new-page)"))
                for m in tree.xpath("//*[local-name()='measure']")
            ]
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["lyric_font_size_pt"], 40.0)
            self.assertEqual(lyric_font.get("font-size"), "40")
            self.assertEqual(lyric_font.get("font-family"), "Noto Sans Condensed")
            self.assertEqual(before_breaks, after_breaks)
            self.assertTrue(report["source_system_breaks_preserved"])
            system_distances = report["system_distance_mm_by_system"]
            self.assertEqual(len(system_distances), 2)
            self.assertGreater(
                system_distances[0]["system_distance_mm"],
                system_distances[1]["system_distance_mm"],
            )
            second_system_start = next(
                measure for measure in tree.xpath("//*[local-name()='measure']")
                if (
                    measure.xpath("string(./*[local-name()='print']/@new-system)") == "yes"
                    or measure.xpath("string(./*[local-name()='print']/@new-page)") == "yes"
                )
            )
            encoded_distance = second_system_start.xpath(
                "string(./*[local-name()='print']/*[local-name()='system-layout']/*[local-name()='system-distance'])"
            )
            scaling_ratio = 40.0 / 7.0
            self.assertAlmostEqual(
                float(encoded_distance),
                system_distances[0]["system_distance_mm"] * scaling_ratio,
                delta=1.0,
            )
            self.assertNotAlmostEqual(
                float(encoded_distance),
                system_distances[1]["system_distance_mm"] * scaling_ratio,
                delta=1.0,
            )
            for lyric in lyrics:
                for attr in ("font-size", "font-family", "font-weight"):
                    self.assertNotIn(attr, lyric.attrib)
            self.assertTrue(all(
                text.get("font-family") == "Noto Sans Condensed"
                and text.get("font-size") == "40"
                and text.get("font-weight") == "bold"
                for text in tree.xpath("//*[local-name()='lyric']/*[local-name()='text']")
            ))

    def test_width_estimator_uses_96dpi_and_scales_chord_size_independently(self):
        font = _font(None, 32.95)
        self.assertIsNotNone(font)
        self.assertEqual(getattr(font, "size", None), round(32.95 * 96.0 / 72.0))
        lyric_width = _text_width_mm("Hồng ân Chúa", 32.95, font)
        chord_width = _text_width_mm("Bbmaj7", 18.0, font)
        self.assertGreater(lyric_width, 0.0)
        self.assertGreater(chord_width, 0.0)
        # Same glyph face, smaller chord point size: width must scale
        # proportionally rather than reusing the lyric's full font size.
        expected_ratio = 18.0 / 32.95
        actual_ratio = chord_width / _text_width_mm("Bbmaj7", 32.95, font)
        self.assertAlmostEqual(actual_ratio, expected_ratio, delta=0.015)

    def test_chord_width_uses_complete_musicxml_kind_text_once(self):
        harmony = etree.fromstring(
            b"""<harmony>
              <root><root-step>B</root-step><root-alter>-1</root-alter></root>
              <kind text="Bbmaj7">major-seventh</kind>
            </harmony>"""
        )
        self.assertEqual(_harmony_text(harmony), "Bbmaj7")

    def test_layout_optimizer_preserves_both_beam_levels_for_two_sixteenth_notes(self):
        source_xml = """<score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time>
              <clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>16th</type>
              <beam number="1">begin</beam><beam number="2">begin</beam></note>
            <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>16th</type>
              <beam number="1">end</beam><beam number="2">end</beam></note>
          </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "sixteenths.musicxml"
            output_path = Path(tmp) / "sixteenths.layout.musicxml"
            input_path.write_text(source_xml, encoding="utf-8")
            report = optimize_musicxml_layout(
                input_path, output_path, target_system_count=1, lyric_font_size_pt=14.0
            )
            self.assertEqual(report["status"], "PASS")
            tree = etree.parse(str(output_path))
            beams = [
                [(beam.get("number"), (beam.text or "").strip()) for beam in note if etree.QName(beam).localname == "beam"]
                for note in tree.xpath("//*[local-name()='note']")
            ]
            self.assertEqual(beams, [
                [("1", "begin"), ("2", "begin")],
                [("1", "end"), ("2", "end")],
            ])
            self.assertFalse(report["music_content_changed"])

    def test_optimizer_preserves_existing_rest_count(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            source.write_text(XML, encoding="utf-8")
            before = etree.parse(str(source)).xpath(
                "//*[local-name()='note'][*[local-name()='rest']]"
            )
            optimize_musicxml_layout(source, output, systems_per_page=2, target_system_count=2)
            after = etree.parse(str(output)).xpath(
                "//*[local-name()='note'][*[local-name()='rest']]"
            )
            self.assertEqual(len(before), len(after))


    def test_optimizer_uses_defaults_for_lyric_font_without_invalid_lyric_attributes(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            source.write_text(XML, encoding="utf-8")
            report = optimize_musicxml_layout(
                source,
                output,
                systems_per_page=4,
                target_system_count=2,
                lyric_font_size_pt=14.0,
                lyric_font_family="Noto Sans Condensed",
            )
            tree = etree.parse(str(output))
            lyrics = tree.xpath("//*[local-name()='lyric']")
            self.assertTrue(lyrics)
            for lyric in lyrics:
                for attr in ("font-size", "font-family", "font-weight"):
                    self.assertNotIn(attr, lyric.attrib)
            lyric_font = tree.xpath("//*[local-name()='lyric-font']")[0]
            self.assertEqual(lyric_font.get("font-family"), "Noto Sans Condensed")
            self.assertEqual(lyric_font.get("font-size"), "14")
            self.assertEqual(report["status"], "PASS")



    def test_chorus_is_renumbered_to_first_lyric_row_without_changing_notes_or_melisma(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            score = XML.replace(
                '<note><rest/><duration>8</duration><voice>1</voice><type>half</type></note>',
                '<note><pitch><step>G</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><lyric number="4"><syllabic>single</syllabic><text>Hồng</text><extend type="start"/></lyric></note>',
                1,
            )
            source.write_text(score, encoding="utf-8")
            report = normalize_section_lyric_numbers(
                source,
                output,
                [{
                    "section_id": "chorus",
                    "lyric_number": 4,
                    "start_measure": 4,
                    "end_measure": 4,
                }],
            )
            tree = etree.parse(str(output))
            chorus_lyric = tree.xpath(
                "//*[local-name()='measure' and @number='4']"
                "//*[local-name()='lyric'][*[local-name()='text' and text()='Hồng']]"
            )[0]
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["lyric_elements_renumbered"], 1)
            self.assertTrue(report["note_events_preserved"])
            self.assertEqual(chorus_lyric.get("number"), "1")
            self.assertEqual(
                chorus_lyric.xpath("string(./*[local-name()='extend']/@type)"),
                "start",
            )
            self.assertEqual(len(tree.xpath("//*[local-name()='measure']")), 4)
            self.assertEqual(len(tree.xpath("//*[local-name()='note']")), 4)

    def test_chorus_renumbering_rejects_overlapping_verse_section(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            score = XML.replace(
                '<note><rest/><duration>8</duration><voice>1</voice><type>half</type></note>',
                '<note><pitch><step>G</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><lyric number="4"><syllabic>single</syllabic><text>Hồng</text></lyric></note>',
                1,
            )
            source.write_text(score, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "chorus_measure_range_overlaps_existing_display_row"):
                normalize_section_lyric_numbers(
                    source, output, [
                        {"section_id": "verse_1", "lyric_number": 1, "start_measure": 3, "end_measure": 4},
                        {"section_id": "chorus", "lyric_number": 4, "start_measure": 4, "end_measure": 4},
                    ],
                )

    def test_chorus_renumbering_rejects_same_note_row_collision(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "out.musicxml"
            score = XML.replace(
                '<note><rest/><duration>8</duration><voice>1</voice><type>half</type></note>',
                '<note><pitch><step>G</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><lyric number="1"><syllabic>single</syllabic><text>đi</text></lyric><lyric number="4"><syllabic>single</syllabic><text>Hồng</text></lyric></note>',
                1,
            )
            source.write_text(score, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "target_lyric_number_already_exists"):
                normalize_section_lyric_numbers(
                    source, output, [{
                        "section_id": "chorus", "lyric_number": 4,
                        "start_measure": 4, "end_measure": 4,
                    }],
                )


    def test_terminal_height_page_packing_rebalances_a_single_system_orphan(self):
        breaks, distribution, budget = _pack_systems_by_vertical_budget(
            [98.0, 98.0, 98.0, 98.0, 61.0, 61.0, 61.0, 61.0],
            page_height_mm=228.6,
            margin_mm=6.35,
            max_systems_per_page=4,
            terminal_heights_mm=[90.0, 90.0, 90.0, 90.0, 55.0, 55.0, 55.0, 55.0],
        )
        self.assertGreater(budget, 200.0)
        self.assertEqual(distribution, [2, 2, 2, 2])
        self.assertEqual(breaks, [2, 4, 6])

    def test_lyrics_are_anchored_at_least_ten_points_below_lowest_note(self):
        self.assertEqual(MIN_LYRIC_STAFF_CLEARANCE_PT, 10.0)

    def test_optimizer_reserves_vertical_lane_before_next_system_chords(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "multi_verse.musicxml"
            output = Path(td) / "optimized.musicxml"
            score = XML
            for word, second, third in (
                ("Con", "Gọi", "Đường"),
                ("đi", "theo", "khó"),
                ("về", "mặc", "cùng"),
            ):
                lyric = (
                    f'<lyric number="1"><syllabic>single</syllabic><text>{word}</text></lyric>'
                )
                expanded = (
                    lyric
                    + f'<lyric number="2"><syllabic>single</syllabic><text>{second}</text></lyric>'
                    + f'<lyric number="3"><syllabic>single</syllabic><text>{third}</text></lyric>'
                )
                score = score.replace(lyric, expanded, 1)
            score = score.replace(
                '<measure number="2">',
                '<measure number="2"><harmony><root><root-step>D</root-step></root>'
                '<kind>minor</kind></harmony>',
                1,
            )
            source.write_text(score, encoding="utf-8")
            report = optimize_musicxml_layout(
                source,
                output,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=4,
                target_system_count=4,
                lyric_font_size_pt=32.95,
                lyric_font_family="Noto Sans Condensed",
            )
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["system_count"], 4)
            first = report["system_distance_mm_by_system"][0]
            second = report["system_distance_mm_by_system"][1]
            self.assertEqual(first["system_chord_labels"], [])
            self.assertEqual(second["system_chord_labels"], ["Dminor"])
            self.assertEqual(first["chord_clearance_before_next_system_mm"], 30.0)
            self.assertEqual(second["chord_clearance_before_next_system_mm"], 0.0)
            self.assertEqual(first["vertical_flow_order"], "staff_then_all_verse_rows_then_next_staff")
            self.assertEqual(first["gap_after_lyric_block_mm"], 38.0)
            self.assertFalse(report["music_content_changed"])

if __name__ == "__main__":
    unittest.main()
