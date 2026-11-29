"""Configuration dataclasses and TOML loader."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import tomllib
from typing import Any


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
    mode: str = "auto"  # auto | evdev | signal | manual
    button: str | int = "right_click"
    exit_key: str | int = "f9"
    delay_seconds: float = 1.5


@dataclass
class CaptureConfig:
    backend: str = "auto"  # auto | pipewire | grim | x11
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

    with path.open("rb") as f:
        raw = tomllib.load(f)

    if isinstance(raw.get("trigger"), dict):
        _apply_section(cfg.trigger, raw["trigger"])
    if isinstance(raw.get("capture"), dict):
        _apply_section(cfg.capture, raw["capture"])
    if isinstance(raw.get("ocr"), dict):
        _apply_section(cfg.ocr, raw["ocr"])
    if isinstance(raw.get("tts"), dict):
        _apply_section(cfg.tts, raw["tts"])

    return cfg, path
