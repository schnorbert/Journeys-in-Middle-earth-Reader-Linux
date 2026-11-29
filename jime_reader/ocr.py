"""Image cropping, preprocessing, and Tesseract OCR."""

from __future__ import annotations

import io
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

try:
    from PIL import Image, ImageOps, ImageStat

    HAS_PIL = True
except ImportError:  # pragma: no cover - fallback for distros without python3-pil
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    ImageStat = None  # type: ignore[assignment]
    HAS_PIL = False

from .config import CaptureConfig, OcrConfig


class OcrError(RuntimeError):
    """Raised when OCR cannot run."""


class RawRGBFrame:
    """Minimal Pillow-free RGBX frame container for systems without python3-pil."""

    def __init__(self, width: int, height: int, rgbx_bytes: bytes, stride: int) -> None:
        self.size = (width, height)
        self.width = width
        self.height = height
        self.rgbx_bytes = rgbx_bytes
        self.stride = stride

    def to_grayscale_pgm(self, cfg: CaptureConfig, ocr_cfg: OcrConfig) -> bytes:
        w, h = self.size
        left = max(0, min(w - 1, round(w * cfg.x)))
        top = max(0, min(h - 1, round(h * cfg.y)))
        right = max(left + 1, min(w, round(w * (cfg.x + cfg.width))))
        bottom = max(top + 1, min(h, round(h * (cfg.y + cfg.height))))

        crop_w = right - left
        crop_h = bottom - top
        gray = bytearray(crop_w * crop_h)
        buf = self.rgbx_bytes
        stride = self.stride
        total = 0
        idx = 0
        for row in range(top, bottom):
            row_start = row * stride + left * 4
            for col in range(crop_w):
                p = row_start + col * 4
                # Integer luma approximation: 0.299 R + 0.587 G + 0.114 B
                luma = (77 * buf[p] + 150 * buf[p + 1] + 29 * buf[p + 2]) >> 8
                gray[idx] = luma
                total += luma
                idx += 1

        if ocr_cfg.auto_invert_dark and gray and (total / len(gray)) < ocr_cfg.dark_threshold:
            for i in range(len(gray)):
                gray[i] = 255 - gray[i]

        # 2x integer nearest upscale when scale >= 1.5
        if ocr_cfg.scale and ocr_cfg.scale >= 1.5:
            out_w = crop_w * 2
            out_h = crop_h * 2
            scaled = bytearray(out_w * out_h)
            for y in range(crop_h):
                src_row = y * crop_w
                dst_row1 = (y * 2) * out_w
                dst_row2 = dst_row1 + out_w
                for x in range(crop_w):
                    val = gray[src_row + x]
                    dx = x * 2
                    scaled[dst_row1 + dx] = val
                    scaled[dst_row1 + dx + 1] = val
                    scaled[dst_row2 + dx] = val
                    scaled[dst_row2 + dx + 1] = val
            header = f"P5\n{out_w} {out_h}\n255\n".encode("ascii")
            return header + bytes(scaled)

        header = f"P5\n{crop_w} {crop_h}\n255\n".encode("ascii")
        return header + bytes(gray)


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
        resampling = getattr(Image, "Resampling", Image)
        gray = gray.resize((new_w, new_h), resampling.LANCZOS)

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
        env_bin = os.environ.get("JIME_TESSERACT_BIN", "").strip()
        if env_bin and Path(env_bin).is_file():
            self._binary: str | None = env_bin
        else:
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
        frame: Any,
        *,
        debug_save_path: Path | None = None,
    ) -> str:
        if isinstance(frame, RawRGBFrame):
            image_bytes = frame.to_grayscale_pgm(self._capture_cfg, self._ocr_cfg)
            if debug_save_path is not None:
                debug_save_path.with_suffix(".pgm").write_bytes(image_bytes)
        else:
            cropped = crop_region(frame, self._capture_cfg)
            processed = preprocess_for_ocr(cropped, self._ocr_cfg)

            if debug_save_path is not None:
                processed.save(debug_save_path)

            buf = io.BytesIO()
            processed.save(buf, format="PNG")
            image_bytes = buf.getvalue()

        assert self._binary is not None
        cmd = [
            self._binary,
            "stdin",
            "stdout",
            "-l",
            self._ocr_cfg.language,
            "--psm",
            str(self._ocr_cfg.psm),
        ]
        proc = subprocess.run(cmd, input=image_bytes, capture_output=True, check=False)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise OcrError(f"tesseract exited with code {proc.returncode}: {err}")

        return clean_ocr_text(proc.stdout.decode("utf-8", "replace"))
