"""Offline text-to-speech via Piper TTS (with optional espeak-ng fallback)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

from .config import TtsConfig, data_dir, repo_root


class TtsError(RuntimeError):
    """Raised when no working TTS engine or audio player is available."""


def find_piper_binary(configured: str = "") -> Path | None:
    """Locate the `piper` executable."""
    if configured:
        p = Path(configured).expanduser()
        if p.is_file():
            return p
        found = shutil.which(configured)
        if found:
            return Path(found)
        raise TtsError(f"Configured piper binary not found: {configured}")

    env_bin = os.environ.get("JIME_PIPER_BIN", "").strip()
    if env_bin:
        p = Path(env_bin).expanduser()
        if p.is_file():
            return p

    candidates = [
        repo_root() / "piper" / "piper",
        data_dir() / "piper" / "piper",
        Path.home() / ".local" / "bin" / "piper",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    for name in ("piper", "piper-tts"):
        found = shutil.which(name)
        if found:
            return Path(found)

    return None


def find_piper_model(configured: str = "") -> Path | None:
    """Locate a Piper `.onnx` voice model."""
    if configured:
        p = Path(configured).expanduser()
        if p.is_file():
            return p
        raise TtsError(f"Configured Piper voice model not found: {configured}")

    env_model = os.environ.get("JIME_PIPER_MODEL", "").strip()
    if env_model:
        p = Path(env_model).expanduser()
        if p.is_file():
            return p

    search_dirs = [
        repo_root() / "models",
        data_dir() / "models",
        Path.home() / ".local" / "share" / "piper",
    ]
    found_models: list[Path] = []
    for directory in search_dirs:
        if directory.is_dir():
            found_models.extend(sorted(directory.glob("*.onnx")))

    if not found_models:
        return None

    # Prefer English narrator models if multiple exist
    for prefix in ("en_GB-", "en_US-", "en_"):
        for model in found_models:
            if model.name.startswith(prefix):
                return model
    return found_models[0]


def read_model_sample_rate(model_path: Path, default: int = 22050) -> int:
    """Read `audio.sample_rate` from `<model>.onnx.json` if present."""
    meta_path = Path(f"{model_path}.json")
    if not meta_path.is_file():
        return default
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        rate = int(data.get("audio", {}).get("sample_rate", default))
        return rate if rate > 0 else default
    except Exception:
        return default


def build_raw_player_cmd(player: str, sample_rate: int) -> list[str]:
    """Build a raw 16-bit signed LE mono PCM player command."""
    choice = player.lower()
    if choice == "auto":
        for candidate in ("pw-play", "paplay", "aplay", "ffplay"):
            if shutil.which(candidate):
                choice = candidate
                break
        else:
            raise TtsError(
                "No supported audio player found. Install one of: pipewire-utils (pw-play), "
                "pulseaudio-utils (paplay), alsa-utils (aplay), or ffmpeg (ffplay)."
            )

    if choice == "pw-play":
        return [
            "pw-play",
            "--raw",
            "--format",
            "s16",
            "--rate",
            str(sample_rate),
            "--channels",
            "1",
            "-",
        ]
    if choice == "paplay":
        return [
            "paplay",
            "--raw",
            f"--rate={sample_rate}",
            "--format=s16le",
            "--channels=1",
        ]
    if choice == "aplay":
        return [
            "aplay",
            "-q",
            "-r",
            str(sample_rate),
            "-f",
            "S16_LE",
            "-t",
            "raw",
            "-c",
            "1",
            "-",
        ]
    if choice == "ffplay":
        return [
            "ffplay",
            "-nodisp",
            "-autoexit",
            "-loglevel",
            "quiet",
            "-f",
            "s16le",
            "-ar",
            str(sample_rate),
            "-ch_layout",
            "mono",
            "-i",
            "-",
        ]
    raise TtsError(f"Unsupported audio_player setting: {player!r}")


class Speaker:
    """Offline narrator using Piper TTS, with automatic interruption and optional espeak-ng fallback."""

    def __init__(self, cfg: TtsConfig) -> None:
        self._cfg = cfg
        self._lock = threading.Lock()
        self._active_procs: list[subprocess.Popen[bytes]] = []
        self._piper_bin = find_piper_binary(cfg.piper_bin)
        self._model_path = find_piper_model(cfg.model_path)
        self._espeak_bin = shutil.which("espeak-ng") or shutil.which("espeak")

        if self._piper_bin and self._model_path:
            self.backend_name = f"piper ({self._model_path.stem})"
            self._sample_rate = read_model_sample_rate(self._model_path)
            # Validate audio player early
            self._player_cmd = build_raw_player_cmd(cfg.audio_player, self._sample_rate)
        elif cfg.fallback_espeak and self._espeak_bin:
            self.backend_name = "espeak-ng (fallback — run ./install.sh for Piper neural voices)"
            self._sample_rate = 22050
            self._player_cmd = []
        else:
            missing: list[str] = []
            if not self._piper_bin:
                missing.append("piper binary")
            if not self._model_path:
                missing.append("Piper .onnx voice model")
            raise TtsError(
                f"Missing {' and '.join(missing)}. Run ./install.sh to download Piper and a voice model."
            )

    def stop(self) -> None:
        """Immediately stop any active narration."""
        with self._lock:
            procs = self._active_procs
            self._active_procs = []

        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
        for proc in procs:
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass

    def speak(self, text: str) -> None:
        """Speak text asynchronously, interrupting any previous narration."""
        cleaned = text.strip()
        if not cleaned:
            return

        self.stop()

        if self._piper_bin and self._model_path:
            self._speak_piper(cleaned)
        elif self._espeak_bin:
            self._speak_espeak(cleaned)

    def _speak_piper(self, text: str) -> None:
        assert self._piper_bin is not None
        assert self._model_path is not None

        piper_cmd = [
            str(self._piper_bin),
            "--model",
            str(self._model_path),
            "--length_scale",
            str(self._cfg.length_scale),
            "--sentence_silence",
            str(self._cfg.sentence_silence),
            "--output-raw",
        ]

        piper_proc = subprocess.Popen(
            piper_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert piper_proc.stdout is not None
        player_proc = subprocess.Popen(
            self._player_cmd,
            stdin=piper_proc.stdout,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Allow piper_proc to receive SIGPIPE if player_proc is terminated
        piper_proc.stdout.close()

        with self._lock:
            self._active_procs = [player_proc, piper_proc]

        def _feed() -> None:
            try:
                assert piper_proc.stdin is not None
                piper_proc.stdin.write(text.encode("utf-8") + b"\n")
                piper_proc.stdin.close()
            except OSError:
                pass

        threading.Thread(target=_feed, daemon=True).start()

    def _speak_espeak(self, text: str) -> None:
        assert self._espeak_bin is not None
        proc = subprocess.Popen(
            [self._espeak_bin, "--stdin"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with self._lock:
            self._active_procs = [proc]

        def _feed() -> None:
            try:
                assert proc.stdin is not None
                proc.stdin.write(text.encode("utf-8") + b"\n")
                proc.stdin.close()
            except OSError:
                pass

        threading.Thread(target=_feed, daemon=True).start()
