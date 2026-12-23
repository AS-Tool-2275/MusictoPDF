import tempfile
import unittest
from pathlib import Path

from lxml import etree
from musicxml_qa import validate_and_repair_musicxml


def _two_underfull_measures() -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>2</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type></note>
    </measure>
    <measure number="2">
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type></note>
    </measure>
  </part>
</score-partwise>
"""


class NoAutomaticMergeTests(unittest.TestCase):
    def test_musicxml_qa_does_not_merge_split_bars_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "input.musicxml"
            output = Path(td) / "output.musicxml"
            source.write_text(_two_underfull_measures(), encoding="utf-8")
            report = validate_and_repair_musicxml(source, output)
            tree = etree.parse(str(output))
            self.assertEqual(len(tree.xpath("//*[local-name()='measure']")), 2)
            self.assertEqual(report["summary"]["split_measure_merges"], 0)
            self.assertEqual(report["summary"]["rests"], 0)
            self.assertTrue(report["summary"]["core_music_hash_preserved"])


if __name__ == "__main__":
    unittest.main()
