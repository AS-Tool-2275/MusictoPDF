import json
import tempfile
import unittest
from pathlib import Path

from lxml import etree

from omr_rest_reconcile import reconcile_partial_boundary_rests


def _musicxml(events: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>10080</divisions>
        <time><beats>2</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      {events}
    </measure>
  </part>
</score-partwise>
"""


def _note(step: str, duration: int = 5040) -> str:
    return f"""<note>
      <pitch><step>{step}</step><octave>4</octave></pitch>
      <duration>{duration}</duration><voice>1</voice><type>eighth</type>
    </note>"""


def _rest(duration: int = 2520, hidden: bool = False) -> str:
    attr = ' print-object="no"' if hidden else ""
    return f"""<note{attr}><rest/><duration>{duration}</duration><voice>1</voice><type>16th</type></note>"""


def _omr(path: Path, positions=None, rests=None) -> None:
    path.write_text(json.dumps({
        "pages": [{
            "score": {
                "measures": [{"left": 0.1, "right": 0.9, "top": 0.1, "bottom": 0.15}],
                "notes": [
                    {"measureIndex": 0, "positionInMeasure": value}
                    for value in (positions if positions is not None else [0.42, 0.81])
                ],
                "rests": rests or [],
            }
        }]
    }), encoding="utf-8")


class OMRRestReconcileTests(unittest.TestCase):
    def test_removes_unsupported_leading_and_trailing_rests_in_allowed_bar(self):
        score = _musicxml(_rest(7560) + _note("A") + _note("C") + _rest(2520))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(score, encoding="utf-8")
            _omr(omr)
            report = reconcile_partial_boundary_rests(
                source, omr, output, partial_measures=["1"]
            )
            tree = etree.parse(str(output))
            measure = tree.xpath("//*[local-name()='measure']")[0]
            self.assertEqual(len(measure.xpath("./*[local-name()='note'][*[local-name()='pitch']]")), 2)
            self.assertEqual(len(measure.xpath("./*[local-name()='note'][*[local-name()='rest']]")), 0)
            self.assertEqual(report["summary"]["boundary_rests_removed"], 2)
            self.assertEqual(report["status"], "PASS")

    def test_preserves_source_detected_leading_rest_but_removes_unobserved_trailing_padding(self):
        score = _musicxml(_rest(5040) + _note("A") + _note("C") + _rest(2520))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(score, encoding="utf-8")
            _omr(omr, rests=[
                {"measureIndex": 0, "positionInMeasure": 0.18, "durationBeats": 0.5, "kind": "LITERAL"}
            ])
            report = reconcile_partial_boundary_rests(
                source, omr, output, partial_measures=["1"]
            )
            tree = etree.parse(str(output))
            measure = tree.xpath("//*[local-name()='measure']")[0]
            rests = measure.xpath("./*[local-name()='note'][*[local-name()='rest']]")
            self.assertEqual(len(rests), 1)
            self.assertEqual(rests[0].xpath("string(*[local-name()='duration'])"), "5040")
            self.assertEqual(report["summary"]["boundary_rests_preserved"], 1)
            self.assertEqual(report["summary"]["boundary_rests_removed"], 1)

    def test_preserves_internal_rest(self):
        score = _musicxml(_note("A") + _rest(5040) + _note("C"))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(score, encoding="utf-8")
            _omr(omr, positions=[0.20, 0.80])
            report = reconcile_partial_boundary_rests(
                source, omr, output, partial_measures=["1"]
            )
            tree = etree.parse(str(output))
            self.assertEqual(len(tree.xpath("//*[local-name()='measure']/*[local-name()='note'][*[local-name()='rest']]")), 1)
            self.assertEqual(report["summary"]["internal_rests_preserved"], 1)
            self.assertEqual(report["summary"]["boundary_rests_removed"], 0)

    def test_does_not_change_hidden_rests(self):
        score = _musicxml(_rest(5040, hidden=True) + _note("A") + _note("C"))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(score, encoding="utf-8")
            _omr(omr)
            report = reconcile_partial_boundary_rests(
                source, omr, output, partial_measures=["1"]
            )
            tree = etree.parse(str(output))
            hidden = tree.xpath("//*[local-name()='measure']/*[local-name()='note'][@print-object='no']")
            self.assertEqual(len(hidden), 1)
            self.assertEqual(report["summary"]["hidden_rests_preserved"], 1)

    def test_skips_measure_when_omr_note_count_disagrees(self):
        score = _musicxml(_rest(7560) + _note("A") + _note("C") + _rest(2520))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(score, encoding="utf-8")
            _omr(omr, positions=[0.42])
            report = reconcile_partial_boundary_rests(
                source, omr, output, partial_measures=["1"]
            )
            tree = etree.parse(str(output))
            self.assertEqual(len(tree.xpath("//*[local-name()='measure']/*[local-name()='note'][*[local-name()='rest']]")), 2)
            self.assertEqual(report["summary"]["skipped"], 1)
            self.assertEqual(report["status"], "REVIEW")


if __name__ == "__main__":
    unittest.main()
