import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from PIL import Image

from jime_reader.cli import ReaderSession
from jime_reader.config import AppConfig
from jime_reader.tts import (
    build_raw_player_cmd,
    find_piper_binary,
    find_piper_model,
    read_model_sample_rate,
)


class _FakeCapture:
    def grab(self) -> Image.Image:
        return Image.new("RGB", (64, 64))


class _FakeOCR:
    def __init__(self, outputs: list[str]) -> None:
        self._outputs = list(outputs)

    def extract_text(
        self,
        _frame: Image.Image,
        *,
        debug_save_path: Path | None = None,
        box: tuple[int, int, int, int] | None = None,
        require_black_box: bool = False,
    ) -> str:
        return self._outputs.pop(0) if self._outputs else ""


class _FakeSpeaker:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    def speak(self, text: str) -> None:
        self.spoken.append(text)


class TestTtsAndSession(unittest.TestCase):
    def test_read_model_sample_rate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "voice.onnx"
            meta = Path(tmp) / "voice.onnx.json"
            model.write_bytes(b"")
            meta.write_text(json.dumps({"audio": {"sample_rate": 16000}}), encoding="utf-8")
            self.assertEqual(read_model_sample_rate(model), 16000)

    def test_build_raw_player_cmds(self) -> None:
        self.assertEqual(
            build_raw_player_cmd("pw-play", 22050),
            ["pw-play", "--raw", "--format", "s16", "--rate", "22050", "--channels", "1", "-"],
        )
        self.assertEqual(
            build_raw_player_cmd("aplay", 16000),
            ["aplay", "-q", "-r", "16000", "-f", "S16_LE", "-t", "raw", "-c", "1", "-"],
        )

    def test_session_skips_duplicate_text(self) -> None:
        cfg = AppConfig()
        cfg.ocr.skip_duplicate = True
        speaker = _FakeSpeaker()
        session = ReaderSession(
            cfg,
            _FakeCapture(),  # type: ignore[arg-type]
            _FakeOCR(["Shadow approaches.", "Shadow approaches.", "New chapter."]),  # type: ignore[arg-type]
            speaker,  # type: ignore[arg-type]
        )
        session.read_now()
        session.read_now()
        session.read_now()
        self.assertEqual(speaker.spoken, ["Shadow approaches.", "New chapter."])

    def test_appimage_env_var_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "piper"
            fake_model = Path(tmp) / "en_GB-alan-medium.onnx"
            fake_bin.write_bytes(b"#!/bin/sh\n")
            fake_model.write_bytes(b"onnx")
            with mock.patch.dict(
                os.environ,
                {"JIME_PIPER_BIN": str(fake_bin), "JIME_PIPER_MODEL": str(fake_model)},
            ):
                self.assertEqual(find_piper_binary(), fake_bin)
                self.assertEqual(find_piper_model(), fake_model)


if __name__ == "__main__":
    unittest.main()
