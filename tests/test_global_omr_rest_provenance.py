import json
import tempfile
import unittest
from pathlib import Path

from lxml import etree

from omr_rest_reconcile import reconcile_unbacked_omr_rests


def _score_xml(events: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>2</beats><beat-type>4</beat-type></time></attributes>
      {events}
    </measure>
  </part>
</score-partwise>
"""


def _pitch(step: str) -> str:
    return f"""<note><pitch><step>{step}</step><octave>4</octave></pitch>
      <duration>4</duration><voice>1</voice><type>quarter</type></note>"""


def _rest(duration: int = 2) -> str:
    return f"""<note><rest/><duration>{duration}</duration><voice>1</voice><type>16th</type></note>"""


def _omr(note_positions, rest_positions=None):
    return {"pages": [{
        "score": {
            "measures": [{"left": 0.1, "right": 0.9, "top": 0.1, "bottom": 0.2}],
            "notes": [{
                "measureIndex": 0,
                "positionInMeasure": position,
                "leadingRestBeats": 0.0,
                "followingRestBeats": 0.0,
            } for position in note_positions],
            "rests": [{
                "measureIndex": 0,
                "positionInMeasure": position,
                "durationBeats": 0.5,
                "kind": "LITERAL",
            } for position in (rest_positions or [])],
        }
    }]}


class GlobalOmrRestProvenanceTests(unittest.TestCase):
    def _run(self, events, omr, temp):
        root = Path(temp)
        source, omr_file, output = (
            root / "source.musicxml", root / "source.omr.json", root / "clean.musicxml"
        )
        source.write_text(_score_xml(events), encoding="utf-8")
        omr_file.write_text(json.dumps(omr), encoding="utf-8")
        report = reconcile_unbacked_omr_rests(source, omr_file, output)
        return report, etree.parse(str(output))

    def test_global_cleanup_preserves_boundary_rests_when_beat_hint_is_unknown(self):
        events = _rest(2) + _pitch("C") + _pitch("D") + _rest(2)
        omr = _omr([0.3, 0.7])
        for note in omr["pages"][0]["score"]["notes"]:
            note.pop("leadingRestBeats", None)
            note.pop("followingRestBeats", None)
        with tempfile.TemporaryDirectory() as td:
            report, tree = self._run(events, omr, td)
            self.assertEqual(report["status"], "REVIEW")
            self.assertEqual(report["summary"]["unsupported_boundary_rests_removed"], 0)
            self.assertEqual(report["summary"]["unverified_boundary_rests_preserved"], 2)
            self.assertEqual(report["summary"]["source_backed_boundary_rests_preserved"], 0)
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 2)

    def test_allowlisted_partial_measure_removes_only_unobserved_rests_with_missing_beat_hint(self):
        events = _rest(2) + _pitch("C") + _pitch("D") + _rest(2)
        omr = _omr([0.3, 0.7])
        for note in omr["pages"][0]["score"]["notes"]:
            note.pop("leadingRestBeats", None)
            note.pop("followingRestBeats", None)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.musicxml"
            omr_file = root / "source.omr.json"
            output = root / "clean.musicxml"
            source.write_text(_score_xml(events), encoding="utf-8")
            omr_file.write_text(json.dumps(omr), encoding="utf-8")
            report = reconcile_unbacked_omr_rests(
                source, omr_file, output, partial_measures=["1"]
            )
            tree = etree.parse(str(output))
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["summary"]["unsupported_boundary_rests_removed"], 2)
            self.assertEqual(report["summary"]["explicit_partial_boundary_rests_removed"], 2)
            self.assertTrue(report["pitched_event_signature_preserved"])
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 0)
            self.assertEqual(len(tree.xpath("//*[local-name()='pitch']")), 2)
            self.assertEqual(
                tree.xpath("string(//*[local-name()='measure']/@implicit)"), "yes"
            )

    def test_allowlisted_measure_still_preserves_explicit_nonzero_omr_rest_hint(self):
        events = _rest(2) + _pitch("C") + _pitch("D") + _rest(2)
        omr = _omr([0.3, 0.7])
        for note in omr["pages"][0]["score"]["notes"]:
            note["leadingRestBeats"] = 0.5
            note["followingRestBeats"] = 0.5
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.musicxml"
            omr_file = root / "source.omr.json"
            output = root / "clean.musicxml"
            source.write_text(_score_xml(events), encoding="utf-8")
            omr_file.write_text(json.dumps(omr), encoding="utf-8")
            report = reconcile_unbacked_omr_rests(
                source, omr_file, output, partial_measures=["1"]
            )
            tree = etree.parse(str(output))
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["summary"]["unsupported_boundary_rests_removed"], 0)
            self.assertEqual(report["summary"]["source_backed_boundary_rests_preserved"], 2)
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 2)

    def test_removes_all_unbacked_leading_and_trailing_rests(self):
        events = _rest(2) + _pitch("C") + _pitch("D") + _rest(2)
        with tempfile.TemporaryDirectory() as td:
            report, tree = self._run(events, _omr([0.3, 0.7]), td)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["summary"]["unsupported_boundary_rests_removed"], 2)
            self.assertEqual(report["summary"]["rest_events_before"], 2)
            self.assertEqual(report["summary"]["rest_events_after"], 0)
            self.assertEqual(report["summary"]["pitched_events_before"], 2)
            self.assertEqual(report["summary"]["pitched_events_after"], 2)
            self.assertEqual(report["music_events_added"], 0)
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 0)
            self.assertEqual(len(tree.xpath("//*[local-name()='pitch']")), 2)
            measure = tree.xpath("//*[local-name()='measure']")[0]
            self.assertEqual(measure.get("implicit"), "yes")

    def test_preserves_source_backed_leading_rest(self):
        events = _rest(2) + _pitch("C") + _pitch("D")
        with tempfile.TemporaryDirectory() as td:
            report, tree = self._run(events, _omr([0.3, 0.7], [0.1]), td)
            self.assertEqual(report["summary"]["unsupported_boundary_rests_removed"], 0)
            self.assertEqual(report["summary"]["source_backed_boundary_rests_preserved"], 1)
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 1)

    def test_never_removes_internal_rest_and_flags_missing_omr_evidence(self):
        events = _pitch("C") + _rest(2) + _pitch("D")
        with tempfile.TemporaryDirectory() as td:
            report, tree = self._run(events, _omr([0.2, 0.8]), td)
            self.assertEqual(report["status"], "REVIEW")
            self.assertEqual(report["summary"]["internal_rests_preserved"], 1)
            self.assertEqual(report["summary"]["unverified_internal_rests"], 1)
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 1)

    def test_skips_when_omr_and_musicxml_pitched_counts_disagree(self):
        events = _rest(2) + _pitch("C") + _pitch("D")
        with tempfile.TemporaryDirectory() as td:
            report, tree = self._run(events, _omr([0.5]), td)
            self.assertEqual(report["status"], "REVIEW")
            self.assertEqual(report["summary"]["unsupported_boundary_rests_removed"], 0)
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 1)
            self.assertEqual(
                report["skipped_measures"][0]["reason"],
                "per_measure_pitched_note_count_mismatch",
            )


if __name__ == "__main__":
    unittest.main()
