import unittest

from lyrics_ocr import _is_chord_line, _is_lyric_line


class LyricsOcrTests(unittest.TestCase):
    def test_chord_symbol_row_is_not_misclassified_as_lyrics(self):
        line = {
            "text": "Dm Bb F Am7",
            "words": [{"text": value} for value in ("Dm", "Bb", "F", "Am7")],
        }
        self.assertTrue(_is_chord_line(line))
        self.assertFalse(_is_lyric_line(line))

    def test_vietnamese_sentence_is_accepted_as_lyric_candidate(self):
        words = ["Hồng", "ân", "Chúa", "như", "là", "mưa", "chứa", "chan"]
        line = {
            "text": " ".join(words),
            "words": [{"text": value} for value in words],
        }
        self.assertFalse(_is_chord_line(line))
        self.assertTrue(_is_lyric_line(line))


if __name__ == "__main__":
    unittest.main()
