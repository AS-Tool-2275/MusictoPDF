import unittest

from pdf_visual_qa import _find_compressed_systems


class CompressedSystemVisualQATests(unittest.TestCase):
    def test_flags_system_below_thirty_percent_width(self):
        pages = [{
            "page": 2,
            "systems": [
                {"width_ratio": 0.91},
                {"width_ratio": 0.241},
            ],
        }]
        self.assertEqual(
            _find_compressed_systems(pages),
            [{"page": 2, "system": 2, "width_ratio": 0.241}],
        )

    def test_does_not_flag_normal_or_threshold_width(self):
        pages = [{
            "page": 1,
            "systems": [
                {"width_ratio": 0.30},
                {"width_ratio": 0.74},
            ],
        }]
        self.assertEqual(_find_compressed_systems(pages), [])

    def test_handles_missing_system_width_conservatively(self):
        pages = [{"page": 1, "systems": [{}]}]
        self.assertEqual(
            _find_compressed_systems(pages),
            [{"page": 1, "system": 1, "width_ratio": 0.0}],
        )


if __name__ == "__main__":
    unittest.main()
