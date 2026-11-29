"""Configuration dataclasses and TOML loader."""

from __future__ import annotations

from dataclasses import dataclass, field
import ast
import os
from pathlib import Path
from typing import Any

try:
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # Python 3.10 fallback (e.g. Ubuntu 22.04)
    try:
        import tomli as tomllib  # type: ignore[import-not-found,no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]


def _parse_simple_toml(text: str) -> dict[str, Any]:
    """Minimal TOML parser for flat [section] key=value configs on Python 3.10."""
    data: dict[str, Any] = {}
    current: dict[str, Any] = data
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sec_name = line[1:-1].strip()
            current = data.setdefault(sec_name, {})
            continue
        if "=" not in line:
            continue
        key, val_str = line.split("=", 1)
        key = key.strip()
        # Strip trailing inline comment outside quotes
        in_quote: str | None = None
        cleaned_chars: list[str] = []
        for ch in val_str:
            if ch in ('"', "'") and (not cleaned_chars or cleaned_chars[-1] != "\\"):
                if in_quote is None:
                    in_quote = ch
                elif in_quote == ch:
                    in_quote = None
            elif ch == "#" and in_quote is None:
                break
            cleaned_chars.append(ch)
        val_clean = "".join(cleaned_chars).strip()
        if val_clean == "true":
            val: Any = True
        elif val_clean == "false":
            val = False
        else:
            val = ast.literal_eval(val_clean)
        current[key] = val
    return data


def config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "jime-reader"


def data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "jime-reader"


def runtime_dir() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime)
    return Path("/tmp")


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


@dataclass
class TriggerConfig:
    mode: str = "watch"  # watch | auto | evdev | signal | manual
    button: str | int = "right_click"
    exit_key: str | int = "f9"
    delay_seconds: float = 1.5
    watch_interval_seconds: float = 0.45


@dataclass
class CaptureConfig:
    backend: str = "auto"  # auto | pipewire | grim | x11
    auto_detect_black_box: bool = True
    x: float = 0.15
    y: float = 0.14
    width: float = 0.70
    height: float = 0.52
    persist_portal_token: bool = True


@dataclass
class OcrConfig:
    language: str = "eng"
    scale: float = 2.0
    psm: int = 6
    auto_invert_dark: bool = True
    dark_threshold: int = 110
    skip_duplicate: bool = True


@dataclass
class TtsConfig:
    piper_bin: str = ""
    model_path: str = ""
    length_scale: float = 1.05
    sentence_silence: float = 0.25
    audio_player: str = "auto"
    fallback_espeak: bool = True


@dataclass
class AppConfig:
    trigger: TriggerConfig = field(default_factory=TriggerConfig)
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    ocr: OcrConfig = field(default_factory=OcrConfig)
    tts: TtsConfig = field(default_factory=TtsConfig)


def _apply_section(target: Any, values: dict[str, Any]) -> None:
    for key, val in values.items():
        if hasattr(target, key):
            setattr(target, key, val)


def find_config_file(explicit_path: str | Path | None = None) -> Path | None:
    if explicit_path is not None:
        path = Path(explicit_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Config file not found: {path}")
        return path

    candidates = [
        Path.cwd() / "config.toml",
        repo_root() / "config.toml",
        config_dir() / "config.toml",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_config(explicit_path: str | Path | None = None) -> tuple[AppConfig, Path | None]:
    cfg = AppConfig()
    path = find_config_file(explicit_path)
    if path is None:
        return cfg, None

    if tomllib is not None:
        with path.open("rb") as f:
            raw = tomllib.load(f)
    else:
        raw = _parse_simple_toml(path.read_text(encoding="utf-8"))

    if isinstance(raw.get("trigger"), dict):
        _apply_section(cfg.trigger, raw["trigger"])
    if isinstance(raw.get("capture"), dict):
        _apply_section(cfg.capture, raw["capture"])
    if isinstance(raw.get("ocr"), dict):
        _apply_section(cfg.ocr, raw["ocr"])
    if isinstance(raw.get("tts"), dict):
        _apply_section(cfg.tts, raw["tts"])

    return cfg, path
