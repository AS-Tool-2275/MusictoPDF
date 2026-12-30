from __future__ import annotations

import unittest

from scoreflow.domain.models import Clef, ClefSign, Duration, Measure, NoteEvent, Pitch, ScoreDocument
from scoreflow.layout.controller import build_layout_plan


class LayoutControllerTests(unittest.TestCase):
    def test_unmapped_score_is_explicitly_review_fallback(self):
        score = ScoreDocument(
            title="test",
            measures=(Measure("m1", "1", (NoteEvent("e1", Duration(1), Pitch("C", 4)),)),),
            clefs={1: Clef(ClefSign.G, 2)},
        )
        result = build_layout_plan(score)
        self.assertEqual(result.status, "REVIEW")
        self.assertEqual(result.authority, "python_native_fallback_grouping")
        self.assertTrue(result.warnings)

    def test_existing_canonical_systems_are_authoritative(self):
        from scoreflow.domain.models import StaffSystem
        score = ScoreDocument(
            title="test",
            measures=(Measure("m1", "1", (NoteEvent("e1", Duration(1), Pitch("C", 4)),)),),
            systems=(StaffSystem("s1", ("m1",), 1, 0),),
            clefs={1: Clef(ClefSign.G, 2)},
        )
        result = build_layout_plan(score)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.authority, "canonical_score_systems")


if __name__ == "__main__":
    unittest.main()
