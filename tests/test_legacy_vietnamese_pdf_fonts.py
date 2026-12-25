import unittest

from source_metadata import _is_legacy_vietnamese_font_name, _legacy_vietnamese_font_encoding


class LegacyVietnamesePdfFontTests(unittest.TestCase):
    def test_detects_vni_font_families(self):
        self.assertTrue(_is_legacy_vietnamese_font_name("VNI-Helve-Condense"))
        self.assertTrue(_is_legacy_vietnamese_font_name("VNI-Helve-Condense-Bold-Italic"))
        self.assertTrue(_is_legacy_vietnamese_font_name("VNI-Times"))
        self.assertTrue(_is_legacy_vietnamese_font_name("VNI Times"))
        self.assertTrue(_is_legacy_vietnamese_font_name("VNI-Book"))


    def test_classifies_vni_windows_separately_from_tcvn3(self):
        self.assertEqual(_legacy_vietnamese_font_encoding("VNI-Times"), "VNI_WINDOWS")
        self.assertEqual(_legacy_vietnamese_font_encoding("VNI Times"), "VNI_WINDOWS")
        self.assertEqual(_legacy_vietnamese_font_encoding(".VnTime"), "TCVN3_OR_ABC")

    def test_detects_tcvn3_and_vn_font_families(self):
        self.assertTrue(_is_legacy_vietnamese_font_name(".VnTime"))
        self.assertTrue(_is_legacy_vietnamese_font_name("TCVN3-ABC"))

    def test_detects_tte_embedded_vietnamese_subset_fonts(self):
        self.assertEqual(_legacy_vietnamese_font_encoding("UBTAOI+TTE2549330t00"), "CUSTOM_EMBEDDED_VIETNAMESE_MAP")
        self.assertTrue(_is_legacy_vietnamese_font_name("XGXWYM+TTE255A910t00"))

    def test_does_not_flag_unicode_fonts_or_music_font(self):
        self.assertFalse(_is_legacy_vietnamese_font_name("Noto Sans"))
        self.assertFalse(_is_legacy_vietnamese_font_name("Times New Roman"))
        self.assertFalse(_is_legacy_vietnamese_font_name("Anastasia Regular"))


if __name__ == "__main__":
    unittest.main()
