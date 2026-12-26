import unittest
from lxml import etree

from scoreflow_engraving_geometry import apply_measure_content_spacing


class ContentAwareMeasureSpacingTests(unittest.TestCase):
    def _measure(self, number):
        return etree.fromstring(f'<measure number="{number}"><note><duration>4</duration></note></measure>')

    def test_applies_measured_content_demand_to_all_synchronized_parts(self):
        first = [self._measure("1"), self._measure("2")]
        second = [self._measure("1"), self._measure("2")]
        report = apply_measure_content_spacing(
            [first, second],
            [
                {"width_mm": 52.0, "rhythmic_demand_mm": 30.0},
                {"width_mm": 34.0, "rhythmic_demand_mm": 32.0},
            ],
            millimeters=7.0,
            tenths=40.0,
            system_starts_0based=[0],
        )
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["measures_updated"], 1)
        for part in (first, second):
            self.assertEqual(
                part[0].xpath("./print/measure-layout/measure-distance/text()"),
                [],
            )
            distance = part[1].xpath("./print/measure-layout/measure-distance/text()")
            self.assertEqual(len(distance), 1)
            self.assertGreater(float(distance[0]), 0.0)

    def test_skips_subthreshold_spacing_without_mutating_music_events(self):
        measure = self._measure("1")
        before = etree.tostring(measure)
        report = apply_measure_content_spacing(
            [[measure]],
            [{"width_mm": 32.1, "rhythmic_demand_mm": 32.0}],
            millimeters=7.0,
            tenths=40.0,
        )
        self.assertEqual(report["measures_updated"], 0)
        self.assertEqual(etree.tostring(measure), before)

    def test_rejects_misaligned_part_measure_counts(self):
        with self.assertRaises(ValueError):
            apply_measure_content_spacing(
                [[self._measure("1")], [self._measure("1"), self._measure("2")]],
                [{"width_mm": 40.0, "rhythmic_demand_mm": 30.0}],
                millimeters=7.0,
                tenths=40.0,
            )


if __name__ == "__main__":
    unittest.main()
