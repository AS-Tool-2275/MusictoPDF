import unittest

from source_metadata import _is_legacy_vietnamese_font_name


class LegacyVietnamesePdfFontTests(unittest.TestCase):
    def test_detects_vni_font_families(self):
        self.assertTrue(_is_legacy_vietnamese_font_name("VNI-Helve-Condense"))
        self.assertTrue(_is_legacy_vietnamese_font_name("VNI-Helve-Condense-Bold-Italic"))

    def test_detects_tcvn3_and_vn_font_families(self):
        self.assertTrue(_is_legacy_vietnamese_font_name(".VnTime"))
        self.assertTrue(_is_legacy_vietnamese_font_name("TCVN3-ABC"))

    def test_does_not_flag_unicode_fonts_or_music_font(self):
        self.assertFalse(_is_legacy_vietnamese_font_name("Noto Sans"))
        self.assertFalse(_is_legacy_vietnamese_font_name("Times New Roman"))
        self.assertFalse(_is_legacy_vietnamese_font_name("Anastasia Regular"))


if __name__ == "__main__":
    unittest.main()
