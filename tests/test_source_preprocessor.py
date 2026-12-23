import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from source_preprocessor import StaffBand, _lyric_lanes, clean_page_for_omr, detect_staff_bands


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

    def test_masks_only_lyric_words_and_preserves_chords_and_notation(self):
        image = self._page_with_one_staff()
        boxes = [
            {"text": "HONG AN CHUA", "confidence": 95, "left": 390, "top": 65, "width": 90, "height": 20,
             "x_center": 435, "y_center": 75},
            {"text": "Dm", "confidence": 93, "left": 520, "top": 170, "width": 40, "height": 18,
             "x_center": 540, "y_center": 179},
            {"text": "Hồng", "confidence": 91, "left": 340, "top": 330, "width": 45, "height": 20,
             "x_center": 362.5, "y_center": 340},
            {"text": "ân", "confidence": 89, "left": 400, "top": 330, "width": 20, "height": 20,
             "x_center": 410, "y_center": 340},
            {"text": "2", "confidence": 90, "left": 120, "top": 205, "width": 10, "height": 20,
             "x_center": 125, "y_center": 215},
            {"text": "—", "confidence": 90, "left": 600, "top": 330, "width": 20, "height": 10,
             "x_center": 610, "y_center": 335},
        ]
        with patch("source_preprocessor._tesseract_boxes", return_value=boxes):
            cleaned, report = clean_page_for_omr(image)

        self.assertEqual(cleaned.size, image.size)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["words_removed"], 2)
        self.assertEqual(report["removed_text_preview"], ["Hồng", "ân"])
        self.assertEqual(report["chord_labels_removed"], 1)
        self.assertTrue(report["chord_labels_masked_for_omr"])
        self.assertTrue(report["title_key_time_and_staff_notation_preserved"])
        self.assertFalse(report["notation_regions_modified"])
        # Chords and lyrics are masked only in the OMR copy. The original
        # image remains intact for Chord OCR and Lyrics OCR.
        self.assertEqual(cleaned.getpixel((400, 70)), image.getpixel((400, 70)))
        self.assertNotEqual(cleaned.getpixel((530, 178)), image.getpixel((530, 178)))
        self.assertNotEqual(cleaned.getpixel((345, 335)), image.getpixel((345, 335)))
        self.assertEqual(cleaned.getpixel((125, 215)), image.getpixel((125, 215)))
        self.assertEqual(image.getpixel((345, 335)), (0, 0, 0))
        self.assertEqual(image.getpixel((530, 178)), (0, 0, 0))
        # An OCR dash in the lyric lane is not a lyric word and must remain.
        self.assertEqual(cleaned.getpixel((610, 335)), image.getpixel((610, 335)))

    def test_plain_ascii_single_letter_and_music_glyphs_are_not_masked(self):
        image = self._page_with_one_staff()
        boxes = [
            {"text": "F", "confidence": 95, "left": 610, "top": 330, "width": 10, "height": 15,
             "x_center": 615, "y_center": 337.5},
            {"text": "=", "confidence": 95, "left": 650, "top": 330, "width": 15, "height": 8,
             "x_center": 657.5, "y_center": 334},
        ]
        with patch("source_preprocessor._tesseract_boxes", return_value=boxes):
            cleaned, report = clean_page_for_omr(image)

        self.assertEqual(report["words_removed"], 0)
        self.assertEqual(report["status"], "REVIEW")
        self.assertEqual(cleaned.tobytes(), image.tobytes())


    def test_lyric_lane_stops_before_next_system_chord_labels(self):
        bands = [
            StaffBand(top=100, bottom=148, spacing=12.0, lines=5),
            StaffBand(top=250, bottom=298, spacing=12.0, lines=5),
        ]
        lanes = _lyric_lanes(bands, image_height=400)
        self.assertEqual(len(lanes), 2)
        # First lane ends before the next system's chord-label area
        # (approximately 2.75 staff spaces above the next staff).
        next_system_chord_lane_top = bands[1].top - 2.75 * bands[1].spacing
        self.assertLess(lanes[0]["bottom"], next_system_chord_lane_top)
        self.assertGreaterEqual(lanes[0]["bottom"], lanes[0]["top"])
        # The last lane is capped below the staff, before page-footer text.
        self.assertEqual(lanes[-1]["bottom"], bands[-1].bottom + 8.0 * bands[-1].spacing)


    def test_verse_number_marker_in_lyric_lane_is_masked(self):
        image = self._page_with_one_staff()
        marker_draw = ImageDraw.Draw(image)
        marker_draw.rectangle((160, 310, 178, 326), fill="black")
        boxes = [
            {"text": "1.", "confidence": 92, "left": 160, "top": 310, "width": 18, "height": 16,
             "x_center": 169, "y_center": 318},
            {"text": "F", "confidence": 95, "left": 610, "top": 330, "width": 10, "height": 15,
             "x_center": 615, "y_center": 337.5},
        ]
        with patch("source_preprocessor._tesseract_boxes", return_value=boxes):
            cleaned, report = clean_page_for_omr(image)

        self.assertEqual(report["words_removed"], 1)
        self.assertEqual(report["removed_text_preview"], ["1."])
        self.assertNotEqual(cleaned.getpixel((165, 315)), image.getpixel((165, 315)))
        self.assertEqual(cleaned.getpixel((615, 337)), image.getpixel((615, 337)))



if __name__ == "__main__":
    unittest.main()
