"""Image cropping, preprocessing, and Tesseract OCR."""

from __future__ import annotations

import io
from pathlib import Path
import re
import shutil
import subprocess

from PIL import Image, ImageOps, ImageStat

from .config import CaptureConfig, OcrConfig


class OcrError(RuntimeError):
    """Raised when OCR cannot run."""


def crop_region(image: Image.Image, cfg: CaptureConfig) -> Image.Image:
    """Crop the normalized screen band matching the original Windows script."""
    w, h = image.size
    left = max(0, min(w - 1, round(w * cfg.x)))
    top = max(0, min(h - 1, round(h * cfg.y)))
    right = max(left + 1, min(w, round(w * (cfg.x + cfg.width))))
    bottom = max(top + 1, min(h, round(h * (cfg.y + cfg.height))))
    return image.crop((left, top, right, bottom))


def preprocess_for_ocr(image: Image.Image, cfg: OcrConfig) -> Image.Image:
    """Convert to grayscale, optionally invert dark themes, enhance contrast, and upscale."""
    gray = image.convert("L")

    if cfg.auto_invert_dark:
        mean_luma = ImageStat.Stat(gray).mean[0]
        if mean_luma < cfg.dark_threshold:
            gray = ImageOps.invert(gray)

    gray = ImageOps.autocontrast(gray, cutoff=1)

    if cfg.scale and cfg.scale != 1.0:
        new_w = max(1, round(gray.width * cfg.scale))
        new_h = max(1, round(gray.height * cfg.scale))
        gray = gray.resize((new_w, new_h), Image.Resampling.LANCZOS)

    return gray


def clean_ocr_text(raw: str) -> str:
    """Clean OCR output for natural TTS narration."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""

    # Rejoin words hyphenated across line breaks
    text = re.sub(r"([A-Za-z])-\n([A-Za-z])", r"\1\2", text)

    # Split into paragraphs on blank lines, drop stray 1-char punctuation/icon noise lines
    paragraphs: list[str] = []
    for block in re.split(r"\n{2,}", text):
        cleaned_lines: list[str] = []
        for line in block.split("\n"):
            line = re.sub(r"[ \t]+", " ", line).strip()
            if not line:
                continue
            # Ignore single non-alphanumeric artifact lines (e.g. "|", "•", "~")
            if len(line) == 1 and not line.isalnum():
                continue
            cleaned_lines.append(line)
        if cleaned_lines:
            paragraphs.append(" ".join(cleaned_lines))

    return "\n\n".join(paragraphs).strip()


class TesseractOCR:
    """Thin wrapper around the `tesseract` CLI (zero compiled Python extensions)."""

    def __init__(self, ocr_cfg: OcrConfig, capture_cfg: CaptureConfig) -> None:
        self._ocr_cfg = ocr_cfg
        self._capture_cfg = capture_cfg
        self._binary = shutil.which("tesseract")
        if self._binary is None:
            raise OcrError(
                "Tesseract OCR is not installed.\n"
                "  Fedora: sudo dnf install tesseract\n"
                "  Debian/Ubuntu: sudo apt install tesseract-ocr\n"
                "  Arch: sudo pacman -S tesseract tesseract-data-eng"
            )

    def extract_text(
        self,
        frame: Image.Image,
        *,
        debug_save_path: Path | None = None,
    ) -> str:
        cropped = crop_region(frame, self._capture_cfg)
        processed = preprocess_for_ocr(cropped, self._ocr_cfg)

        if debug_save_path is not None:
            processed.save(debug_save_path)

        buf = io.BytesIO()
        processed.save(buf, format="PNG")

        cmd = [
            self._binary,
            "stdin",
            "stdout",
            "-l",
            self._ocr_cfg.language,
            "--psm",
            str(self._ocr_cfg.psm),
        ]
        proc = subprocess.run(cmd, input=buf.getvalue(), capture_output=True, check=False)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise OcrError(f"tesseract exited with code {proc.returncode}: {err}")

        return clean_ocr_text(proc.stdout.decode("utf-8", "replace"))
