import json
import tempfile
import unittest
from pathlib import Path

from lxml import etree

from scoreflow_layout_controller import apply_unified_score_layout
from scoreflow_spacing_optimizer import _measure_boundary_profile


def _xml(measures: int = 4) -> str:
    bodies = []
    for index in range(1, measures + 1):
        lyric = f"<lyric number='1'><syllabic>single</syllabic><text>word{index}</text></lyric>"
        tie = "<tie type='start'/>" if index == 2 else ""
        bodies.append(
            f"<measure number='{index}'>"
            "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>"
            "<clef><sign>G</sign><line>2</line></clef></attributes>"
            f"<note>{'<pitch><step>C</step><octave>4</octave></pitch>'}"
            "<duration>4</duration><voice>1</voice><type>whole</type>"
            f"{tie}{lyric}</note></measure>"
        )
    return (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<score-partwise version='4.0'><part-list><score-part id='P1'><part-name>Voice</part-name>"
        "</score-part></part-list><part id='P1'>"
        + "".join(bodies)
        + "</part></score-partwise>"
    )


def _region(left: float, top: float) -> dict:
    return {"left": left, "right": left + 0.3, "top": top, "bottom": top + 0.05}


class UnifiedLayoutControllerTests(unittest.TestCase):
    def test_valid_source_systems_are_locked_and_content_is_preserved(self):
        omr = {
            "pages": [{
                "score": {"measures": [
                    _region(0.1, 0.10), _region(0.5, 0.10),
                    _region(0.1, 0.30), _region(0.5, 0.30),
                ]}
            }]
        }
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "source.musicxml"
            target = folder / "unified.musicxml"
            omr_path = folder / "source_omr.json"
            source.write_text(_xml(), encoding="utf-8")
            omr_path.write_text(json.dumps(omr), encoding="utf-8")
            report = apply_unified_score_layout(
                source, target, omr_json_path=str(omr_path),
                lyric_font_size_pt=14.0, systems_per_page=4,
            )
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["layout_authority"], "source_breaks_locked_with_v2_content_geometry")
            self.assertEqual(report["system_starts_1based"], [1, 3])
            self.assertTrue(report["layout_contract"]["music_event_signature_preserved"])
            tree = etree.parse(str(target))
            measures = tree.xpath("//*[local-name()='part']/*[local-name()='measure']")
            self.assertEqual(
                measures[2].xpath("string(./*[local-name()='print']/@new-system)"),
                "yes",
            )
            self.assertEqual(len(tree.xpath("//*[local-name()='lyric']")), 4)

    def test_musicxml_only_layout_preserves_encoded_system_starts(self):
        tree = etree.fromstring(_xml(37).encode("utf-8"))
        part = next(node for node in tree if etree.QName(node).localname == "part")
        measures = [
            node for node in part
            if etree.QName(node).localname == "measure"
        ]
        source_starts = [1, 6, 11, 16, 20, 24, 29, 33]

        for measure_number in source_starts[1:]:
            marker = etree.Element("print")
            marker.set("new-system", "yes")
            if measure_number == 20:
                marker.set("new-page", "yes")
            measures[measure_number - 1].insert(0, marker)

        # Three verse rows end at measure 19. The chorus (lyric number 4)
        # begins at measure 20, so it must start its own system instead of
        # being folded into the tail of the third-verse system.
        for index, measure in enumerate(measures):
            note = next(
                node for node in measure
                if etree.QName(node).localname == "note"
            )
            lyrics = [
                node for node in note
                if etree.QName(node).localname == "lyric"
            ]
            for lyric in lyrics:
                note.remove(lyric)
            verse_numbers = ("1", "2", "3") if index < 19 else ("4",)
            for verse in verse_numbers:
                lyric = etree.SubElement(note, "lyric", number=verse)
                etree.SubElement(lyric, "syllabic").text = "single"
                etree.SubElement(lyric, "text").text = f"word{verse}_{index + 1}"

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "source_with_encoded_breaks.musicxml"
            target = folder / "unified.musicxml"
            source.write_bytes(etree.tostring(
                tree, encoding="UTF-8", xml_declaration=True, pretty_print=True
            ))
            report = apply_unified_score_layout(
                source,
                target,
                omr_json_path=None,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=4,
                lyric_font_size_pt=32.95,
                automation_mode="assisted",
                auto_fit_lyric_size=False,
            )

            self.assertEqual(report["status"], "PASS", report)
            self.assertEqual(
                report["layout_authority"],
                "musicxml_encoded_breaks_locked_with_v2_content_geometry",
            )
            self.assertEqual(report["source_layout_status"], "PASS")
            self.assertEqual(report["source_system_starts_1based"], source_starts)
            self.assertEqual(report["source_page_break_before_measure_1based"], [20])
            self.assertEqual(
                report["source_layout_report"]["source_page_break_before_measure_1based"],
                [20],
            )
            self.assertEqual(report["system_starts_1based"], source_starts)
            self.assertEqual(report["page_break_before_systems_1based"], [20])
            self.assertEqual(report["systems_per_page_actual"][0], 2)
            self.assertGreaterEqual(len(report["systems_per_page_actual"]), 2)
            self.assertEqual(
                [item["lyric_verse_rows"] for item in report["system_distance_mm_by_system"]],
                [3, 3, 3, 3, 1, 1, 1, 1],
            )
            self.assertEqual(report["music_content_changed"], False)

            output_tree = etree.parse(str(target))
            output_measures = output_tree.xpath(
                "//*[local-name()='part'][1]/*[local-name()='measure']"
            )
            actual_starts = [1] + [
                index + 1 for index, measure in enumerate(output_measures[1:], 1)
                if measure.xpath(
                    "boolean(./*[local-name()='print'][@new-system='yes' or @new-page='yes'])"
                )
            ]
            self.assertEqual(actual_starts, source_starts)
            self.assertTrue(target.is_file())

    def test_untrusted_source_map_falls_back_to_one_phrase_aware_dp_authority(self):
        omr = {
            "pages": [{
                "score": {"measures": [
                    _region(0.1, 0.10), _region(0.5, 0.10), _region(0.1, 0.30),
                ]}
            }]
        }
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "source.musicxml"
            target = folder / "unified.musicxml"
            omr_path = folder / "source_omr.json"
            source.write_text(_xml(), encoding="utf-8")
            omr_path.write_text(json.dumps(omr), encoding="utf-8")
            report = apply_unified_score_layout(
                source, target, omr_json_path=str(omr_path),
                lyric_font_size_pt=14.0, systems_per_page=4,
            )
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["layout_authority"], "v1_phrase_aware_dp_with_v2_content_geometry")
            self.assertEqual(report["source_layout_status"], "REVIEW")
            self.assertTrue(report["layout_contract"]["single_layout_authority"])
            self.assertTrue(target.is_file())

    def test_encore_vocal_automatic_profile_is_reported_and_enables_safe_auto_fit(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source.musicxml"
            target = Path(temp) / "encore.musicxml"
            source.write_text(_xml(), encoding="utf-8")
            report = apply_unified_score_layout(
                source, target, lyric_font_size_pt=14.0,
                engraving_style="encore_vocal", automation_mode="automatic",
            )
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["engraving_profile"], "encore_vocal")
            self.assertEqual(report["automation_mode"], "automatic")
            self.assertTrue(report["automation_policy"]["lyrics_aware_spacing"])
            self.assertTrue(report["automation_policy"]["largest_safe_lyric_size"])
            self.assertEqual(report["automation_policy"]["minimum_lyric_scale"], 0.85)
            self.assertEqual(report["automation_policy"]["unsafe_ambiguity_action"], "REVIEW")
            self.assertFalse(report["automation_policy"]["bounded_render_correction_loop"])
            self.assertTrue(report["layout_contract"]["single_layout_authority"])
            self.assertFalse(report["music_content_changed"])

    def test_unknown_automation_mode_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source.musicxml"
            target = Path(temp) / "encore.musicxml"
            source.write_text(_xml(), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unsupported automation mode"):
                apply_unified_score_layout(
                    source, target, automation_mode="guess",
                )

    def test_phrase_boundary_profile_preserves_ties_and_syllable_continuations(self):
        tied = etree.fromstring(
            "<measure><note><tie type='start'/><lyric><syllabic>begin</syllabic>"
            "<text>mu</text></lyric></note></measure>"
        )
        phrase_end = etree.fromstring(
            "<measure><note><lyric><syllabic>single</syllabic><text>vẹn.</text>"
            "</lyric></note></measure>"
        )
        self.assertGreater(_measure_boundary_profile(tied)["break_penalty"], 0)
        self.assertLess(_measure_boundary_profile(phrase_end)["break_penalty"], 0)


if __name__ == "__main__":
    unittest.main()
