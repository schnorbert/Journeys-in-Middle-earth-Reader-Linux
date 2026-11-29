import tempfile
from pathlib import Path
import unittest

from jime_reader.config import _parse_simple_toml, load_config


class TestConfig(unittest.TestCase):
    def test_load_toml_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.toml"
            cfg_file.write_text(
                """
[trigger]
mode = "signal"
button = "middle_click"
delay_seconds = 0.75

[capture]
x = 0.10
width = 0.80

[ocr]
language = "deu"
scale = 3.0

[tts]
length_scale = 0.9
""",
                encoding="utf-8",
            )
            cfg, loaded_path = load_config(cfg_file)
            self.assertEqual(loaded_path, cfg_file)
            self.assertEqual(cfg.trigger.mode, "signal")
            self.assertEqual(cfg.trigger.button, "middle_click")
            self.assertAlmostEqual(cfg.trigger.delay_seconds, 0.75)
            self.assertAlmostEqual(cfg.capture.x, 0.10)
            self.assertAlmostEqual(cfg.capture.width, 0.80)
            self.assertAlmostEqual(cfg.capture.y, 0.14)  # default preserved
            self.assertEqual(cfg.ocr.language, "deu")
            self.assertAlmostEqual(cfg.ocr.scale, 3.0)
            self.assertAlmostEqual(cfg.tts.length_scale, 0.9)

    def test_missing_explicit_config_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            load_config("/tmp/nonexistent-jime-reader-config.toml")

    def test_simple_toml_fallback_parser(self) -> None:
        parsed = _parse_simple_toml(
            """
# comment
[trigger]
mode = "evdev" # inline comment
delay_seconds = 1.25
enabled = true
count = 3
"""
        )
        self.assertEqual(
            parsed,
            {"trigger": {"mode": "evdev", "delay_seconds": 1.25, "enabled": True, "count": 3}},
        )


if __name__ == "__main__":
    unittest.main()
