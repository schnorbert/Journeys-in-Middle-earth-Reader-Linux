"""Command-line interface and main orchestration loop."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
import signal
import sys
import threading
import time

from . import __version__
from .capture import CaptureError, ScreenCapture, create_capture
from .config import AppConfig, config_dir, load_config
from .ocr import OcrError, TesseractOCR, box_visual_signature, detect_black_dialog_box
from .trigger import (
    discover_evdev_devices,
    pid_file_path,
    resolve_input_code,
    run_evdev_loop,
    run_manual_loop,
    send_trigger_signal,
)
from .tts import Speaker, TtsError


class ReaderSession:
    """Coordinates debounced triggers -> frame grab -> OCR -> offline Piper TTS."""

    def __init__(
        self,
        cfg: AppConfig,
        capture: ScreenCapture,
        ocr: TesseractOCR,
        speaker: Speaker,
        *,
        debug_save: Path | None = None,
        verbose: bool = False,
        on_text: Callable[[str], None] | None = None,
    ) -> None:
        self._cfg = cfg
        self._capture = capture
        self._ocr = ocr
        self._speaker = speaker
        self._debug_save = debug_save
        self._verbose = verbose
        self._on_text = on_text

        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._ocr_lock = threading.Lock()
        self._last_text = ""

    def schedule_read(self, *, delay: float | None = None) -> None:
        """Schedule a capture+OCR+TTS pass after `delay` seconds (debounces rapid clicks)."""
        wait = self._cfg.trigger.delay_seconds if delay is None else delay
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            if wait <= 0:
                self._timer = None
                threading.Thread(target=self.read_now, daemon=True).start()
            else:
                timer = threading.Timer(wait, self.read_now)
                timer.daemon = True
                self._timer = timer
                timer.start()

    def cancel_pending(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def read_now(
        self,
        *,
        force: bool = False,
        box: tuple[int, int, int, int] | None = None,
        require_black_box: bool = False,
    ) -> str:
        """Capture the current frame, run OCR, and narrate any recognized text."""
        with self._ocr_lock:
            try:
                frame = self._capture.grab()
                text = self._ocr.extract_text(
                    frame,
                    debug_save_path=self._debug_save,
                    box=box,
                    require_black_box=require_black_box,
                )
            except (CaptureError, OcrError) as exc:
                print(f"[jime-reader] Error: {exc}", file=sys.stderr, flush=True)
                return ""

            if not text:
                if self._verbose:
                    print("[jime-reader] No text detected in capture region.", flush=True)
                return ""

            if not force and self._cfg.ocr.skip_duplicate and text == self._last_text:
                if self._verbose:
                    print("[jime-reader] Skipping duplicate text.", flush=True)
                return text

            self._last_text = text
            preview = text.replace("\n", " ")
            if len(preview) > 120:
                preview = preview[:117] + "..."
            print(f"[jime-reader] Reading: {preview}", flush=True)
            if self._on_text is not None:
                self._on_text(text)
            self._speaker.speak(text)
            return text

    def run_watch_loop(
        self,
        stop_event: threading.Event,
        *,
        is_enabled: Callable[[], bool] | None = None,
    ) -> None:
        """Continuously watch the captured window and auto-read new black story boxes."""
        interval = max(0.15, float(self._cfg.trigger.watch_interval_seconds))
        last_read_sig: str | None = None
        pending_sig: str | None = None
        absent_polls = 0

        while not stop_event.is_set():
            if is_enabled is not None and not is_enabled():
                pending_sig = None
                stop_event.wait(timeout=interval)
                continue

            try:
                frame = self._capture.grab()
            except CaptureError as exc:
                if self._verbose:
                    print(f"[jime-reader] Watch grab error: {exc}", file=sys.stderr, flush=True)
                stop_event.wait(timeout=interval)
                continue

            box = detect_black_dialog_box(frame)
            if box is None:
                pending_sig = None
                absent_polls += 1
                # After dialog disappears for ~1s, allow re-reading if the same box reappears later
                if absent_polls >= 2:
                    last_read_sig = None
                    self._last_text = ""
                stop_event.wait(timeout=interval)
                continue

            absent_polls = 0
            sig = box_visual_signature(frame, box)
            if sig == last_read_sig:
                pending_sig = None
                stop_event.wait(timeout=interval)
                continue

            # Require 2 consecutive matching polls so fade-in animations finish cleanly
            if sig == pending_sig:
                last_read_sig = sig
                pending_sig = None
                self.read_now(force=False, box=box, require_black_box=True)
            else:
                pending_sig = sig

            stop_event.wait(timeout=interval)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jime-reader",
        description=(
            "Linux OCR + offline Piper TTS narrator for "
            "The Lord of the Rings: Journeys in Middle-earth."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-c", "--config", type=Path, help="Path to config.toml")
    parser.add_argument(
        "--trigger",
        choices=("watch", "auto", "evdev", "signal", "manual"),
        help="Trigger mode (default from config: watch)",
    )
    parser.add_argument(
        "--no-black-box",
        action="store_true",
        help="Disable automatic black dialog box detection and use the fixed crop region",
    )
    parser.add_argument(
        "--button",
        help="Mouse/key trigger in evdev mode (e.g. right_click, middle_click, side_back, or code)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        help="Delay in seconds after trigger before OCR (default: 1.5)",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "pipewire", "grim", "x11"),
        help="Screen capture backend (default: auto)",
    )
    parser.add_argument("--lang", help="Tesseract OCR language code (default: eng)")
    parser.add_argument("--model", help="Path to Piper .onnx voice model")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Capture once, read aloud, and exit",
    )
    parser.add_argument(
        "--trigger-now",
        action="store_true",
        help="Send SIGUSR1 to a running jime-reader instance (for GNOME/KDE keyboard shortcuts)",
    )
    parser.add_argument(
        "--test-tts",
        metavar="TEXT",
        help="Speak TEXT using the configured TTS engine and exit (skips capture/OCR)",
    )
    parser.add_argument(
        "--debug-save",
        nargs="?",
        const=Path("/tmp/jime-reader-last.png"),
        type=Path,
        help="Save preprocessed OCR crop image (default: /tmp/jime-reader-last.png)",
    )
    parser.add_argument(
        "--reset-portal",
        action="store_true",
        help="Delete saved Wayland ScreenCast restore token before starting",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Open the desktop app window (used automatically when double-clicking the AppImage)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.trigger_now:
        try:
            pid = send_trigger_signal()
            print(f"[jime-reader] Triggered running instance (PID {pid}).")
            return 0
        except RuntimeError as exc:
            print(f"[jime-reader] {exc}", file=sys.stderr)
            return 1

    if args.reset_portal:
        token_file = config_dir() / "portal_restore_token"
        if token_file.is_file():
            token_file.unlink()
            print(f"[jime-reader] Removed saved portal token: {token_file}")

    try:
        cfg, cfg_path = load_config(args.config)
    except Exception as exc:
        print(f"[jime-reader] Config error: {exc}", file=sys.stderr)
        return 1

    if args.trigger:
        cfg.trigger.mode = args.trigger
    if args.no_black_box:
        cfg.capture.auto_detect_black_box = False
    if args.button:
        cfg.trigger.button = args.button
    if args.delay is not None:
        cfg.trigger.delay_seconds = args.delay
    if args.backend:
        cfg.capture.backend = args.backend
    if args.lang:
        cfg.ocr.language = args.lang
    if args.model:
        cfg.tts.model_path = args.model

    if cfg_path and args.verbose:
        print(f"[jime-reader] Loaded config: {cfg_path}")

    if args.gui:
        from .gui import launch_gui

        return launch_gui(cfg, debug_save=args.debug_save, verbose=args.verbose)

    try:
        speaker = Speaker(cfg.tts)
    except TtsError as exc:
        print(f"[jime-reader] TTS error: {exc}", file=sys.stderr)
        return 1

    print(f"[jime-reader] TTS engine: {speaker.backend_name}")

    if args.test_tts is not None:
        speaker.speak(args.test_tts)
        # Wait for playback to finish before exiting
        while True:
            with speaker._lock:
                alive = any(p.poll() is None for p in speaker._active_procs)
            if not alive:
                break
            time.sleep(0.1)
        return 0

    try:
        ocr = TesseractOCR(cfg.ocr, cfg.capture)
        capture = create_capture(cfg.capture)
    except (OcrError, CaptureError) as exc:
        print(f"[jime-reader] Initialization error: {exc}", file=sys.stderr)
        return 1

    stop_event = threading.Event()
    pid_path = pid_file_path()

    try:
        with capture:
            session = ReaderSession(
                cfg,
                capture,
                ocr,
                speaker,
                debug_save=args.debug_save,
                verbose=args.verbose,
            )

            if args.once:
                if args.delay and args.delay > 0:
                    time.sleep(args.delay)
                session.read_now()
                while True:
                    with speaker._lock:
                        alive = any(p.poll() is None for p in speaker._active_procs)
                    if not alive:
                        break
                    time.sleep(0.1)
                return 0

            # Write PID file and register SIGUSR1 so `--trigger-now` works in every mode
            pid_path.write_text(str(os_getpid()), encoding="utf-8")

            def _on_sigusr1(_signum: int, _frame: object) -> None:
                threading.Thread(
                    target=lambda: session.read_now(force=True), daemon=True
                ).start()

            def _on_stop(_signum: int, _frame: object) -> None:
                stop_event.set()

            signal.signal(signal.SIGUSR1, _on_sigusr1)
            signal.signal(signal.SIGINT, _on_stop)
            signal.signal(signal.SIGTERM, _on_stop)

            mode = cfg.trigger.mode.lower()
            if mode in ("auto", "watch"):
                print(
                    "[jime-reader] Watching for black story dialog boxes automatically! "
                    "(Ctrl+C to quit, or trigger manually via `jime-reader --trigger-now`.)"
                )
                session.run_watch_loop(stop_event)
            elif mode == "evdev":
                trigger_code = resolve_input_code(cfg.trigger.button)
                exit_code = (
                    resolve_input_code(cfg.trigger.exit_key) if cfg.trigger.exit_key else None
                )
                print(
                    f"[jime-reader] Ready! Trigger={cfg.trigger.button} (delay {cfg.trigger.delay_seconds}s), "
                    f"exit={cfg.trigger.exit_key or 'Ctrl+C'}."
                )
                run_evdev_loop(
                    trigger_code=trigger_code,
                    exit_code=exit_code,
                    on_trigger=session.schedule_read,
                    stop_event=stop_event,
                )
            elif mode in ("manual", "signal"):
                print(
                    "[jime-reader] Ready! Press Enter here to read, or trigger via shortcut: "
                    "`jime-reader --trigger-now` (type 'q' + Enter or Ctrl+C to quit)."
                )
                run_manual_loop(
                    on_trigger=lambda: session.read_now(force=True),
                    stop_event=stop_event,
                )
            else:
                print(f"[jime-reader] Unknown trigger mode: {mode!r}", file=sys.stderr)
                return 1

            session.cancel_pending()
            speaker.stop()
            return 0
    except (CaptureError, PermissionError, ValueError) as exc:
        print(f"[jime-reader] {exc}", file=sys.stderr)
        return 1
    finally:
        speaker.stop()
        if pid_path.is_file():
            try:
                if pid_path.read_text(encoding="utf-8").strip() == str(os_getpid()):
                    pid_path.unlink(missing_ok=True)
            except OSError:
                pass


def os_getpid() -> int:
    import os

    return os.getpid()
