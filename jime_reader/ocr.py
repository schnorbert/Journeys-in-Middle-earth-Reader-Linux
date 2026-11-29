"""Image cropping, preprocessing, and Tesseract OCR."""

from __future__ import annotations

import hashlib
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

    def to_grayscale_pgm(
        self,
        cfg: CaptureConfig,
        ocr_cfg: OcrConfig,
        *,
        box: tuple[int, int, int, int] | None = None,
    ) -> bytes:
        w, h = self.size
        if box is not None:
            left, top, right, bottom = box
        else:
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

        if box is not None:
            # Erase faint semi-transparent map bleed (<70) and invert to crisp black-on-white
            for i, v in enumerate(gray):
                gray[i] = 255 if v <= 70 else max(0, 255 - ((v - 70) * 255) // 165)
        elif ocr_cfg.auto_invert_dark and gray and (total / len(gray)) < ocr_cfg.dark_threshold:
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


def _sample_rgb(frame: Any, x: int, y: int) -> tuple[int, int, int]:
    if isinstance(frame, RawRGBFrame):
        p = y * frame.stride + x * 4
        b = frame.rgbx_bytes
        return b[p], b[p + 1], b[p + 2]
    px = frame.getpixel((x, y))
    return px[0], px[1], px[2]


def detect_black_dialog_box(frame: Any) -> tuple[int, int, int, int] | None:
    """Detect a pure-black Journeys in Middle-earth dialog box of any size.

    Returns (left, top, right, bottom) cropped slightly inside the border, or
    None if no black dialog box containing light text is visible.
    """
    w, h = frame.size
    if w < 100 or h < 100:
        return None

    step = max(1, min(w, h) // 250)
    sw, sh = w // step, h // step
    if sw < 20 or sh < 20:
        return None

    is_raw = isinstance(frame, RawRGBFrame)
    raw_buf = frame.rgbx_bytes if is_raw else None
    raw_stride = frame.stride if is_raw else 0
    pix = None if is_raw else frame.load()

    # Ignore top/bottom HUD strips
    y_min = int(sh * 0.07)
    y_max = int(sh * 0.89)

    grid: list[bytearray] = []
    row_black = [0] * sh
    for sy in range(sh):
        row = bytearray(sw)
        if y_min <= sy < y_max:
            y = sy * step
            cnt = 0
            if is_raw:
                assert raw_buf is not None
                row_off = y * raw_stride
                for sx in range(sw):
                    p = row_off + (sx * step) * 4
                    if raw_buf[p] <= 14 and raw_buf[p + 1] <= 14 and raw_buf[p + 2] <= 14:
                        row[sx] = 1
                        cnt += 1
            else:
                assert pix is not None
                for sx in range(sw):
                    rgb = pix[sx * step, y]
                    if rgb[0] <= 14 and rgb[1] <= 14 and rgb[2] <= 14:
                        row[sx] = 1
                        cnt += 1
            row_black[sy] = cnt
        grid.append(row)

    # Seed rows where >= 18% of screen width is pure black; bridge dense text rows inside a box
    seed_thresh = int(sw * 0.18)
    max_gap = max(2, int(sh * 0.06))
    min_band_h = max(4, int(sh * 0.05))

    bands: list[tuple[int, int]] = []
    start: int | None = None
    last_seed: int | None = None
    for sy in range(y_min, y_max):
        if row_black[sy] >= seed_thresh:
            if start is None:
                start = sy
            last_seed = sy
        elif start is not None and last_seed is not None and (sy - last_seed) > max_gap:
            if (last_seed + 1) - start >= min_band_h:
                bands.append((start, last_seed + 1))
            start = None
            last_seed = None
    if start is not None and last_seed is not None and (last_seed + 1) - start >= min_band_h:
        bands.append((start, last_seed + 1))

    best_box: tuple[int, int, int, int] | None = None
    best_area = 0
    for by1, by2 in bands:
        bh = by2 - by1
        # Border walls have 0% pure black; even columns over a semi-transparent map tile have >= 15%
        col_thresh = max(2, int(bh * 0.15))
        cur_l: int | None = None
        best_l, best_r = 0, 0
        for sx in range(sw):
            col_cnt = 0
            for sy in range(by1, by2):
                col_cnt += grid[sy][sx]
            if col_cnt >= col_thresh:
                if cur_l is None:
                    cur_l = sx
            else:
                if cur_l is not None:
                    if sx - cur_l > best_r - best_l:
                        best_l, best_r = cur_l, sx
                    cur_l = None
        if cur_l is not None and sw - cur_l > best_r - best_l:
            best_l, best_r = cur_l, sw

        bw = best_r - best_l
        # Reject tiny strips and full-screen black fades/loading screens
        if bw < int(sw * 0.20) or bw > int(sw * 0.95):
            continue

        # Refine top/bottom strictly inside [best_l, best_r)
        row_inner_thresh = bw * 0.18
        ry1, ry2 = by1, by2
        while ry1 > y_min and sum(grid[ry1 - 1][best_l:best_r]) >= row_inner_thresh:
            ry1 -= 1
        while ry1 < ry2 and sum(grid[ry1][best_l:best_r]) < row_inner_thresh:
            ry1 += 1
        while ry2 < y_max and sum(grid[ry2][best_l:best_r]) >= row_inner_thresh:
            ry2 += 1
        while ry2 > ry1 and sum(grid[ry2 - 1][best_l:best_r]) < row_inner_thresh:
            ry2 -= 1

        rh = ry2 - ry1
        if rh < min_band_h or rh > int(sh * 0.84):
            continue

        total_cells = bw * rh
        black_cells = sum(sum(grid[sy][best_l:best_r]) for sy in range(ry1, ry2))
        if black_cells < total_cells * 0.35:
            continue

        # Confirm light-colored text exists inside the black box (ignore empty black panels)
        bright_cells = 0
        for sy in range(ry1, ry2):
            y = sy * step
            if is_raw:
                assert raw_buf is not None
                row_off = y * raw_stride
                for sx in range(best_l, best_r):
                    p = row_off + (sx * step) * 4
                    if raw_buf[p] >= 125 and raw_buf[p + 1] >= 125 and raw_buf[p + 2] >= 125:
                        bright_cells += 1
            else:
                assert pix is not None
                for sx in range(best_l, best_r):
                    rgb = pix[sx * step, y]
                    if rgb[0] >= 125 and rgb[1] >= 125 and rgb[2] >= 125:
                        bright_cells += 1
        if bright_cells < max(3, int(total_cells * 0.0015)):
            continue

        area = bw * rh
        if area > best_area:
            best_area = area
            pad = max(3, int(min(w, h) * 0.005))
            x1 = min(w - 1, best_l * step + pad)
            y1 = min(h - 1, ry1 * step + pad)
            x2 = max(x1 + 1, min(w, best_r * step - pad))
            y2 = max(y1 + 1, min(h, ry2 * step - pad))
            best_box = (x1, y1, x2, y2)

    return best_box


def box_visual_signature(frame: Any, box: tuple[int, int, int, int]) -> str:
    """Fast coarse signature of a dialog box so unchanged frames skip OCR completely."""
    x1, y1, x2, y2 = box
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    h = hashlib.blake2b(digest_size=12)
    # Quantize dimensions slightly so 1-2px jitter doesn't retrigger
    h.update(f"{x1 // 8},{y1 // 8},{bw // 8},{bh // 8}:".encode("ascii"))

    cols, rows = 32, 16
    bits = bytearray(cols * rows)
    idx = 0
    for ry in range(rows):
        py = y1 + (ry * bh) // rows
        for rx in range(cols):
            px = x1 + (rx * bw) // cols
            r, g, b = _sample_rgb(frame, px, py)
            # Coarse 4-level brightness bucket (ignores subtle compression jitter)
            luma = (77 * r + 150 * g + 29 * b) >> 8
            bits[idx] = 1 if luma >= 90 else 0
            idx += 1
    h.update(bits)
    return h.hexdigest()


def crop_region(image: Image.Image, cfg: CaptureConfig) -> Image.Image:
    """Crop the normalized screen band matching the original Windows script."""
    w, h = image.size
    left = max(0, min(w - 1, round(w * cfg.x)))
    top = max(0, min(h - 1, round(h * cfg.y)))
    right = max(left + 1, min(w, round(w * (cfg.x + cfg.width))))
    bottom = max(top + 1, min(h, round(h * (cfg.y + cfg.height))))
    return image.crop((left, top, right, bottom))


def preprocess_for_ocr(
    image: Image.Image,
    cfg: OcrConfig,
    *,
    is_black_dialog: bool = False,
) -> Image.Image:
    """Convert to grayscale, clean/invert dark dialog boxes, enhance contrast, and upscale."""
    gray = image.convert("L")

    if is_black_dialog:
        # Clamp semi-transparent map bleed (<= 70) to pure background and invert to black-on-white
        gray = gray.point(lambda v: 255 if v <= 70 else max(0, 255 - ((v - 70) * 255) // 165))
    else:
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
        box: tuple[int, int, int, int] | None = None,
        require_black_box: bool = False,
    ) -> str:
        resolved_box = box
        if resolved_box is None and self._capture_cfg.auto_detect_black_box:
            resolved_box = detect_black_dialog_box(frame)
        if require_black_box and resolved_box is None:
            return ""

        if isinstance(frame, RawRGBFrame):
            image_bytes = frame.to_grayscale_pgm(
                self._capture_cfg, self._ocr_cfg, box=resolved_box
            )
            if debug_save_path is not None:
                debug_save_path.with_suffix(".pgm").write_bytes(image_bytes)
        else:
            cropped = (
                frame.crop(resolved_box)
                if resolved_box is not None
                else crop_region(frame, self._capture_cfg)
            )
            processed = preprocess_for_ocr(
                cropped, self._ocr_cfg, is_black_dialog=(resolved_box is not None)
            )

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
