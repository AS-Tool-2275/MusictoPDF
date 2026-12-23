import json
import tempfile
import unittest
from pathlib import Path

from lxml import etree

from omr_layout_preserve import preserve_source_system_layout


def _xml(measures: int) -> str:
    body = []
    for index in range(measures):
        body.append(f"""<measure number="{index + 1}">
          <attributes><divisions>10080</divisions></attributes>
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>10080</duration><voice>1</voice><type>quarter</type></note>
        </measure>""")
    return """<?xml version="1.0"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">""" + "".join(body) + """</part>
</score-partwise>"""


def _region(left: float, top: float) -> dict:
    return {"left": left, "right": left + 0.3, "top": top, "bottom": top + 0.05}


class OMRLayoutPreserveTests(unittest.TestCase):
    def test_preserves_system_and_page_breaks_from_source_omr(self):
        omr = {
            "pages": [{
                "score": {
                    "measures": [
                        _region(0.1, 0.10), _region(0.5, 0.10),
                        _region(0.1, 0.25), _region(0.5, 0.25),
                    ]
                }
            }]
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr_path = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(_xml(4), encoding="utf-8")
            omr_path.write_text(json.dumps(omr), encoding="utf-8")
            report = preserve_source_system_layout(
                source, omr_path, output, systems_per_page=4
            )
            tree = etree.parse(str(output))
            measures = tree.xpath("//*[local-name()='part']/*[local-name()='measure']")
            self.assertEqual(measures[0].xpath("string(./*[local-name()='print']/@new-system)"), "")
            self.assertEqual(measures[2].xpath("string(./*[local-name()='print']/@new-system)"), "yes")
            self.assertEqual(measures[2].xpath("string(./*[local-name()='print']/@new-page)"), "")
            self.assertEqual(report["system_break_measures"], ["3"])
            self.assertEqual(report["page_break_measures"], [])
            self.assertEqual(report["status"], "PASS")

    def test_starts_a_new_page_when_source_page_changes(self):
        omr = {
            "pages": [
                {"score": {"measures": [_region(0.1, 0.10), _region(0.5, 0.10)]}},
                {"score": {"measures": [_region(0.1, 0.10), _region(0.5, 0.10)]}},
            ]
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr_path = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(_xml(4), encoding="utf-8")
            omr_path.write_text(json.dumps(omr), encoding="utf-8")
            report = preserve_source_system_layout(
                source, omr_path, output, systems_per_page=4
            )
            tree = etree.parse(str(output))
            third = tree.xpath("//*[local-name()='measure'][@number='3']/*[local-name()='print']")[0]
            self.assertEqual(third.get("new-system"), "yes")
            self.assertEqual(third.get("new-page"), "yes")
            self.assertEqual(report["page_break_measures"], ["3"])
            self.assertEqual(report["status"], "PASS")

    def test_does_not_add_breaks_when_measure_mapping_is_incomplete(self):
        omr = {
            "pages": [{
                "score": {
                    "measures": [_region(0.1, 0.10), _region(0.5, 0.10)]
                }
            }]
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, omr_path = root / "in.musicxml", root / "out.musicxml", root / "omr.json"
            source.write_text(_xml(4), encoding="utf-8")
            omr_path.write_text(json.dumps(omr), encoding="utf-8")
            report = preserve_source_system_layout(source, omr_path, output)
            tree = etree.parse(str(output))
            self.assertEqual(len(tree.xpath("//*[local-name()='print']")), 0)
            self.assertEqual(report["status"], "REVIEW")


if __name__ == "__main__":
    unittest.main()
