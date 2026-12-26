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
