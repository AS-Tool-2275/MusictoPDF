import unittest

from scoreflow_native_layout import SystemBlock, layout_systems_sequentially


class TestNativeLayout(unittest.TestCase):
    def test_places_staff_and_lyrics_as_one_sequential_block(self):
        result = layout_systems_sequentially(
            [
                SystemBlock("S1", 30, (8, 8), chord_lane_height_mm=5, gap_after_mm=4),
                SystemBlock("S2", 30, (8,), chord_lane_height_mm=5),
            ],
            page_height_mm=120, top_margin_mm=10, bottom_margin_mm=10,
        )
        first, second = result.placements
        self.assertEqual((first.page_number, second.page_number), (1, 1))
        self.assertLessEqual(first.lyric_bottom_mm, second.top_mm + 1e-9)
        self.assertEqual(first.staff_top_mm, first.top_mm + 5)
        self.assertEqual(first.lyric_top_mm, first.staff_top_mm + 30)

    def test_scales_lyrics_only_when_needed_to_fit_remaining_page(self):
        result = layout_systems_sequentially(
            [
                SystemBlock("S1", 30, (10, 10), gap_after_mm=5),
                SystemBlock("S2", 18, (10, 10)),
            ],
            page_height_mm=110, top_margin_mm=10, bottom_margin_mm=10,
            minimum_lyric_scale=0.85,
        )
        first, second = result.placements
        self.assertEqual(first.lyric_scale, 1.0)
        self.assertEqual(second.page_number, 1)
        self.assertGreaterEqual(second.lyric_scale, 0.85)
        self.assertLess(second.lyric_scale, 1.0)

    def test_moves_complete_block_to_next_page_when_minimum_scale_is_not_enough(self):
        result = layout_systems_sequentially(
            [
                SystemBlock("S1", 35, (10, 10), gap_after_mm=5),
                SystemBlock("S2", 35, (10, 10), chord_lane_height_mm=8),
            ],
            page_height_mm=100, top_margin_mm=10, bottom_margin_mm=10,
            minimum_lyric_scale=0.85,
        )
        first, second = result.placements
        self.assertEqual(first.page_number, 1)
        self.assertEqual(second.page_number, 2)
        self.assertEqual(second.lyric_scale, 1.0)

    def test_reports_system_that_cannot_fit_even_on_empty_page(self):
        result = layout_systems_sequentially(
            [SystemBlock("OVERSIZE", 70, (20, 20), chord_lane_height_mm=10)],
            page_height_mm=100, top_margin_mm=10, bottom_margin_mm=10,
        )
        self.assertEqual(result.page_count, 1)
        self.assertTrue(result.warnings)
        self.assertIn("OVERSIZE", result.warnings[0])

    def test_empty_score_has_no_pages(self):
        result = layout_systems_sequentially(
            [], page_height_mm=100, top_margin_mm=10, bottom_margin_mm=10
        )
        self.assertEqual(result.placements, ())
        self.assertEqual(result.page_count, 0)


    def test_rejects_non_finite_system_geometry(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "finite"):
                    SystemBlock("BAD", 30, (value,))

    def test_rejects_non_finite_page_geometry_and_scaling(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            layout_systems_sequentially(
                [SystemBlock("S1", 20)],
                page_height_mm=float("inf"),
                top_margin_mm=10,
                bottom_margin_mm=10,
            )
        with self.assertRaisesRegex(ValueError, "finite"):
            layout_systems_sequentially(
                [SystemBlock("S1", 20)],
                page_height_mm=100,
                top_margin_mm=float("nan"),
                bottom_margin_mm=10,
            )
        with self.assertRaisesRegex(ValueError, "finite"):
            layout_systems_sequentially(
                [SystemBlock("S1", 20)],
                page_height_mm=100,
                top_margin_mm=10,
                bottom_margin_mm=10,
                minimum_lyric_scale=float("nan"),
            )

if __name__ == "__main__":
    unittest.main()
