import unittest
from lxml import etree

from scoreflow_engraving_geometry import apply_measure_content_spacing


class ContentAwareMeasureWidthTests(unittest.TestCase):
    def _measure(self, number):
        return etree.fromstring(
            f'<measure number="{number}"><note><duration>4</duration></note></measure>'
        )

    def test_applies_explicit_widths_to_all_synchronized_parts(self):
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
        self.assertEqual(report["measure_widths_updated"], 2)
        self.assertEqual(first[0].get("width"), "297.143")
        self.assertEqual(first[1].get("width"), "194.286")
        for index in range(2):
            self.assertEqual(first[index].get("width"), second[index].get("width"))

    def test_includes_system_start_and_preserves_existing_coda_distance(self):
        measure = self._measure("1")
        print_node = etree.SubElement(measure, "print")
        layout = etree.SubElement(print_node, "measure-layout")
        etree.SubElement(layout, "measure-distance").text = "118"
        report = apply_measure_content_spacing(
            [[measure]],
            [{"width_mm": 40.0}],
            millimeters=7.0,
            tenths=40.0,
            system_starts_0based=[0],
        )
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(measure.get("width"), "228.571")
        self.assertEqual(
            measure.xpath("./print/measure-layout/measure-distance/text()"),
            ["118"],
        )

    def test_does_not_change_music_events(self):
        measure = self._measure("1")
        before = etree.tostring(measure.xpath("./note")[0])
        apply_measure_content_spacing(
            [[measure]],
            [{"width_mm": 40.0}],
            millimeters=7.0,
            tenths=40.0,
        )
        self.assertEqual(etree.tostring(measure.xpath("./note")[0]), before)

    def test_rejects_misaligned_part_measure_counts(self):
        with self.assertRaises(ValueError):
            apply_measure_content_spacing(
                [[self._measure("1")], [self._measure("1"), self._measure("2")]],
                [{"width_mm": 40.0}],
                millimeters=7.0,
                tenths=40.0,
            )

    def test_rejects_invalid_width_and_scaling(self):
        with self.assertRaises(ValueError):
            apply_measure_content_spacing(
                [[self._measure("1")]], [{"width_mm": 0}],
                millimeters=7.0, tenths=40.0,
            )
        with self.assertRaises(ValueError):
            apply_measure_content_spacing(
                [[self._measure("1")]], [{"width_mm": 40}],
                millimeters=0, tenths=40.0,
            )


if __name__ == "__main__":
    unittest.main()
