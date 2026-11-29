import unittest

from PIL import Image

from jime_reader.config import CaptureConfig, OcrConfig
from jime_reader.ocr import clean_ocr_text, crop_region, preprocess_for_ocr


class TestOcr(unittest.TestCase):
    def test_crop_region_matches_windows_geometry(self) -> None:
        img = Image.new("RGB", (1920, 1080), color=(255, 255, 255))
        cropped = crop_region(img, CaptureConfig())
        # x=0.15 (288), y=0.14 (151), w=0.70 (1344), h=0.52 (562)
        self.assertEqual(cropped.size, (1344, 562))

    def test_preprocess_inverts_dark_and_upscales(self) -> None:
        dark = Image.new("RGB", (100, 50), color=(20, 20, 20))
        out = preprocess_for_ocr(dark, OcrConfig(scale=2.0, auto_invert_dark=True))
        self.assertEqual(out.mode, "L")
        self.assertEqual(out.size, (200, 100))
        # Dark image inverted -> bright pixel value
        self.assertGreater(out.getpixel((50, 25)), 200)

    def test_clean_ocr_text_rejoins_lines_and_keeps_paragraphs(self) -> None:
        raw = (
            "|\n"
            "The road winds through dark-\n"
            "ened woods toward the hills.\n"
            "•\n"
            "\n"
            "A lantern flickers ahead.\n"
            "Prepare for battle.\n"
        )
        cleaned = clean_ocr_text(raw)
        self.assertEqual(
            cleaned,
            "The road winds through darkened woods toward the hills.\n\n"
            "A lantern flickers ahead. Prepare for battle.",
        )


if __name__ == "__main__":
    unittest.main()
