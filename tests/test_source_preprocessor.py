import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from source_preprocessor import clean_page_for_omr, detect_staff_bands


class SourcePreprocessorTests(unittest.TestCase):
    def _page_with_one_staff(self):
        image = Image.new("RGB", (1000, 500), "white")
        draw = ImageDraw.Draw(image)
        for y in (200, 212, 224, 236, 248):
            draw.line((80, y, 920, y), fill="black", width=2)
        # Add visible source text markers outside the staff.
        draw.rectangle((390, 65, 480, 85), fill="black")
        draw.rectangle((520, 150, 560, 168), fill="black")
        draw.rectangle((340, 330, 470, 350), fill="black")
        return image

    def test_detects_five_line_staff_as_one_system(self):
        image = self._page_with_one_staff()
        bands = detect_staff_bands(image)
        self.assertEqual(len(bands), 1)
        self.assertGreaterEqual(bands[0].lines, 5)
        self.assertAlmostEqual(bands[0].spacing, 12.0, delta=1.5)

    def test_masks_title_chord_and_lyrics_but_preserves_key_signature_gutter(self):
        image = self._page_with_one_staff()
        boxes = [
            {"text": "HONG AN CHUA", "confidence": 95, "left": 390, "top": 65, "width": 90, "height": 20,
             "x_center": 435, "y_center": 75},
            {"text": "Dm", "confidence": 93, "left": 520, "top": 150, "width": 40, "height": 18,
             "x_center": 540, "y_center": 159},
            {"text": "Hồng", "confidence": 91, "left": 340, "top": 330, "width": 45, "height": 20,
             "x_center": 362.5, "y_center": 340},
            {"text": "2", "confidence": 90, "left": 120, "top": 205, "width": 10, "height": 20,
             "x_center": 125, "y_center": 215},
        ]
        with patch("source_preprocessor._tesseract_boxes", return_value=boxes):
            cleaned, report = clean_page_for_omr(image)

        self.assertEqual(cleaned.size, image.size)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["words_removed"], 3)
        self.assertEqual(report["words_preserved_near_staff"], 1)
        self.assertEqual(report["removed_text_preview"], ["HONG AN CHUA", "Dm", "Hồng"])
        self.assertNotEqual(cleaned.getpixel((400, 70)), image.getpixel((400, 70)))
        self.assertEqual(cleaned.getpixel((125, 215)), image.getpixel((125, 215)))
        # The original source image is never modified.
        self.assertEqual(image.getpixel((400, 70)), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
