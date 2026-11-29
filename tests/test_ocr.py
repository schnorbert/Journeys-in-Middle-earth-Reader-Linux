import unittest

from PIL import Image, ImageDraw

from jime_reader.config import CaptureConfig, OcrConfig
from jime_reader.ocr import (
    RawRGBFrame,
    box_visual_signature,
    clean_ocr_text,
    crop_region,
    detect_black_dialog_box,
    preprocess_for_ocr,
)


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

    def test_raw_rgb_frame_pgm_fallback(self) -> None:
        # 10x10 dark RGBx image -> cropped & inverted & 2x upscaled into valid P5 PGM
        raw = bytes([10, 10, 10, 255] * 100)
        frame = RawRGBFrame(10, 10, raw, stride=40)
        pgm = frame.to_grayscale_pgm(
            CaptureConfig(x=0.0, y=0.0, width=1.0, height=1.0),
            OcrConfig(scale=2.0, auto_invert_dark=True),
        )
        self.assertTrue(pgm.startswith(b"P5\n20 20\n255\n"))
        pixels = pgm.split(b"\n", 3)[3]
        self.assertEqual(len(pixels), 20 * 20)
        self.assertGreater(pixels[0], 200)

    def test_detect_black_dialog_box_various_sizes(self) -> None:
        # 1. Medium story box on dark-brown leather background
        img = Image.new("RGB", (800, 450), color=(35, 22, 16))
        draw = ImageDraw.Draw(img)
        draw.rectangle((140, 65, 660, 175), fill=(2, 2, 2))
        draw.rectangle((220, 100, 580, 110), fill=(230, 225, 210))
        draw.rectangle((260, 130, 540, 140), fill=(230, 225, 210))
        box = detect_black_dialog_box(img)
        self.assertIsNotNone(box)
        assert box is not None
        self.assertLess(abs(box[0] - 140), 15)
        self.assertLess(abs(box[1] - 65), 15)
        self.assertLess(abs(box[2] - 660), 15)
        self.assertLess(abs(box[3] - 175), 15)

        # 2. Tall chapter box (65% height)
        tall = Image.new("RGB", (800, 450), color=(35, 22, 16))
        tdraw = ImageDraw.Draw(tall)
        tdraw.rectangle((100, 50, 700, 340), fill=(1, 1, 1))
        for y in range(80, 310, 30):
            tdraw.rectangle((160, y, 640, y + 8), fill=(235, 230, 215))
        tbox = detect_black_dialog_box(tall)
        self.assertIsNotNone(tbox)
        assert tbox is not None
        self.assertGreater(tbox[3] - tbox[1], 240)

        # 3. Empty black box (no bright text) -> ignored
        empty = Image.new("RGB", (800, 450), color=(35, 22, 16))
        ImageDraw.Draw(empty).rectangle((140, 65, 660, 175), fill=(2, 2, 2))
        self.assertIsNone(detect_black_dialog_box(empty))

        # 4. Full-screen black loading screen -> ignored
        full_black = Image.new("RGB", (800, 450), color=(0, 0, 0))
        ImageDraw.Draw(full_black).rectangle((300, 200, 500, 220), fill=(240, 240, 240))
        self.assertIsNone(detect_black_dialog_box(full_black))

        # 5. Semi-transparent map bleed through the lower-right of the black box -> still full width
        bleed = Image.new("RGB", (800, 450), color=(35, 22, 16))
        bdraw = ImageDraw.Draw(bleed)
        bdraw.rectangle((140, 65, 660, 175), fill=(2, 2, 2))
        bdraw.rectangle((420, 110, 520, 172), fill=(52, 46, 28))  # map tile bleed
        bdraw.rectangle((220, 100, 580, 110), fill=(230, 225, 210))
        bbox = detect_black_dialog_box(bleed)
        self.assertIsNotNone(bbox)
        assert bbox is not None
        self.assertLess(abs(bbox[0] - 140), 15)
        self.assertLess(abs(bbox[2] - 660), 15)

    def test_box_visual_signature_detects_text_change(self) -> None:
        img1 = Image.new("RGB", (600, 300), color=(2, 2, 2))
        ImageDraw.Draw(img1).rectangle((100, 60, 500, 80), fill=(240, 240, 240))
        img2 = Image.new("RGB", (600, 300), color=(2, 2, 2))
        ImageDraw.Draw(img2).rectangle((100, 180, 500, 200), fill=(240, 240, 240))
        box = (50, 30, 550, 270)
        self.assertEqual(box_visual_signature(img1, box), box_visual_signature(img1, box))
        self.assertNotEqual(box_visual_signature(img1, box), box_visual_signature(img2, box))


if __name__ == "__main__":
    unittest.main()
