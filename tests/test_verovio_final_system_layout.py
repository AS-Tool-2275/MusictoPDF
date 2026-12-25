import unittest

from scoreflow_direct_verovio import build_verovio_options


class VerovioFinalSystemLayoutTests(unittest.TestCase):
    def test_final_system_justification_accepts_short_but_valid_lines(self):
        options = build_verovio_options(
            page_width_mm=406.4,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=4,
        )
        self.assertEqual(options["minLastJustification"], 0.20)

    def test_final_system_justification_is_consistent_across_page_density(self):
        for systems_per_page in (3, 4, 6):
            with self.subTest(systems_per_page=systems_per_page):
                options = build_verovio_options(
                    page_width_mm=406.4,
                    page_height_mm=228.6,
                    margin_mm=6.35,
                    systems_per_page=systems_per_page,
                )
                self.assertLessEqual(options["minLastJustification"], 0.25)


if __name__ == "__main__":
    unittest.main()