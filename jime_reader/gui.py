"""Lightweight desktop window (GTK4 with GTK3 fallback) for double-clicked AppImage launches."""

from __future__ import annotations

import getpass
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import traceback
from typing import Any

from .capture import CaptureError, ScreenCapture, create_capture
from .cli import ReaderSession
from .config import AppConfig, config_dir
from .ocr import OcrError, TesseractOCR
from .trigger import discover_evdev_devices, pid_file_path, resolve_input_code, run_evdev_loop
from .tts import Speaker, TtsError

SAMPLE_LINE = "The Road goes ever on and on, down from the door where it began."


def _load_gtk() -> tuple[int, Any, Any]:
    """Load GTK4 if available, otherwise fall back to GTK3."""
    import gi

    for major, ver in ((4, "4.0"), (3, "3.0")):
        try:
            gi.require_version("Gtk", ver)
            from gi.repository import GLib, Gtk

            return major, Gtk, GLib
        except (ValueError, ImportError):
            continue
    raise RuntimeError(
        "Neither GTK4 nor GTK3 Python bindings are available on this system.\n"
        "Run from a terminal instead, or install python3-gobject / python3-gi."
    )


def launch_gui(cfg: AppConfig, *, debug_save: Path | None = None, verbose: bool = False) -> int:
    """Launch the native desktop window."""
    gtk_major, Gtk, GLib = _load_gtk()

    speaker: Speaker | None = None
    ocr: TesseractOCR | None = None
    init_errors: list[str] = []

    try:
        speaker = Speaker(cfg.tts)
    except TtsError as exc:
        init_errors.append(f"Voice error: {exc}")

    try:
        ocr = TesseractOCR(cfg.ocr, cfg.capture)
    except OcrError as exc:
        init_errors.append(f"OCR error: {exc}")

    state: dict[str, Any] = {
        "running": False,
        "capture": None,
        "session": None,
        "stop_event": None,
        "evdev_thread": None,
    }

    def _box_append(box: Any, child: Any) -> None:
        if gtk_major == 4:
            box.append(child)
        else:
            box.pack_start(child, False, False, 0)

    def _box_append_expand(box: Any, child: Any) -> None:
        if gtk_major == 4:
            child.set_vexpand(True)
            child.set_hexpand(True)
            box.append(child)
        else:
            box.pack_start(child, True, True, 0)

    def _set_margins(widget: Any, px: int) -> None:
        widget.set_margin_top(px)
        widget.set_margin_bottom(px)
        widget.set_margin_start(px)
        widget.set_margin_end(px)

    def _set_wrap(label: Any) -> None:
        if gtk_major == 4:
            label.set_wrap(True)
        else:
            label.set_line_wrap(True)

    # Register SIGUSR1 safely on the main thread (never inside a worker thread!)
    def _on_sigusr1() -> bool:
        sess = state.get("session")
        if sess is not None:
            sess.schedule_read(delay=0.0)
        return True

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, _on_sigusr1)

    def _build_window(app: Any) -> Any:
        if gtk_major == 4:
            win = Gtk.ApplicationWindow(application=app, title="Journeys in Middle-earth Reader")
            win.set_default_size(520, 440)
        else:
            win = Gtk.ApplicationWindow(application=app, title="Journeys in Middle-earth Reader")
            win.set_default_size(520, 440)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        _set_margins(root, 16)
        if gtk_major == 4:
            win.set_child(root)
        else:
            win.add(root)

        # Header + status
        voice_name = speaker.backend_name if speaker else "Unavailable"
        header = Gtk.Label(label="Journeys in Middle-earth Narrator")
        header.set_xalign(0.0)
        _box_append(root, header)

        status_label = Gtk.Label(
            label=(
                "\n".join(init_errors)
                if init_errors
                else f"Voice ready: {voice_name}\nClick 'Start Narrating' and pick the game window."
            )
        )
        status_label.set_xalign(0.0)
        _set_wrap(status_label)
        _box_append(root, status_label)

        def set_status(msg: str) -> None:
            GLib.idle_add(status_label.set_text, msg)

        # Primary action row
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        start_btn = Gtk.Button(label="Start Narrating")
        read_btn = Gtk.Button(label="Read Now")
        stop_voice_btn = Gtk.Button(label="Stop Voice")
        test_btn = Gtk.Button(label="Test Voice")

        read_btn.set_sensitive(False)
        if speaker is None:
            test_btn.set_sensitive(False)
            stop_voice_btn.set_sensitive(False)
        if speaker is None or ocr is None:
            start_btn.set_sensitive(False)

        for b in (start_btn, read_btn, stop_voice_btn, test_btn):
            _box_append(btn_row, b)
        _box_append(root, btn_row)

        # Secondary options row (delay + pick new window)
        opt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        delay_label = Gtk.Label(label=f"Click delay: {cfg.trigger.delay_seconds:.1f}s")
        delay_adj = Gtk.Adjustment(
            value=cfg.trigger.delay_seconds,
            lower=0.0,
            upper=3.0,
            step_increment=0.1,
            page_increment=0.5,
            page_size=0.0,
        )
        delay_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=delay_adj)
        delay_scale.set_draw_value(False)
        delay_scale.set_hexpand(True)

        def _on_delay_changed(_scale: Any) -> None:
            val = round(delay_adj.get_value(), 1)
            cfg.trigger.delay_seconds = val
            delay_label.set_text(f"Click delay: {val:.1f}s")

        delay_scale.connect("value-changed", _on_delay_changed)

        reset_win_btn = Gtk.Button(label="Pick Different Window")

        def _on_reset_portal(_btn: Any) -> None:
            token_file = config_dir() / "portal_restore_token"
            token_file.unlink(missing_ok=True)
            set_status("Saved window choice cleared. Click 'Start Narrating' to pick again.")

        reset_win_btn.connect("clicked", _on_reset_portal)

        _box_append(opt_row, delay_label)
        if gtk_major == 4:
            opt_row.append(delay_scale)
        else:
            opt_row.pack_start(delay_scale, True, True, 0)
        _box_append(opt_row, reset_win_btn)
        _box_append(root, opt_row)

        # Right-click permission helper (only if /dev/input isn't readable yet)
        has_evdev = bool(discover_evdev_devices())
        if not has_evdev:
            perm_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            perm_label = Gtk.Label(
                label=(
                    "Right-click auto-read needs one-time permission (or use 'Read Now' / shortcut)."
                )
            )
            perm_label.set_xalign(0.0)
            _set_wrap(perm_label)
            perm_btn = Gtk.Button(label="Enable Right-Click")

            def _on_enable_right_click(_btn: Any) -> None:
                if not shutil.which("pkexec"):
                    set_status(
                        "pkexec not found. Run once in a terminal: sudo usermod -aG input $USER"
                    )
                    return
                perm_btn.set_sensitive(False)
                user = getpass.getuser()

                def _run_pkexec() -> None:
                    proc = subprocess.run(
                        ["pkexec", "usermod", "-aG", "input", user],
                        capture_output=True,
                        check=False,
                    )
                    if proc.returncode == 0:
                        set_status(
                            "Right-click permission enabled! Log out and log back in once to activate it."
                        )
                    else:
                        err = proc.stderr.decode("utf-8", "replace").strip()
                        set_status(f"Could not update group permission: {err or 'cancelled'}")
                        GLib.idle_add(perm_btn.set_sensitive, True)

                threading.Thread(target=_run_pkexec, daemon=True).start()

            perm_btn.connect("clicked", _on_enable_right_click)
            if gtk_major == 4:
                perm_label.set_hexpand(True)
                perm_box.append(perm_label)
                perm_box.append(perm_btn)
            else:
                perm_box.pack_start(perm_label, True, True, 0)
                perm_box.pack_start(perm_btn, False, False, 0)
            _box_append(root, perm_box)

        # Text preview box
        preview_heading = Gtk.Label(label="Last narrated text:")
        preview_heading.set_xalign(0.0)
        _box_append(root, preview_heading)

        text_view = Gtk.TextView()
        text_view.set_editable(False)
        text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text_buf = text_view.get_buffer()
        scrolled = Gtk.ScrolledWindow()
        if gtk_major == 4:
            scrolled.set_child(text_view)
        else:
            scrolled.add(text_view)
        _box_append_expand(root, scrolled)

        def set_preview(text: str) -> None:
            GLib.idle_add(text_buf.set_text, text)

        def stop_session() -> None:
            if not state["running"]:
                return
            state["running"] = False
            stop_ev = state["stop_event"]
            if stop_ev is not None:
                stop_ev.set()
            sess = state["session"]
            if sess is not None:
                sess.cancel_pending()
            cap: ScreenCapture | None = state["capture"]
            if cap is not None:
                cap.close()
            if speaker is not None:
                speaker.stop()
            state["capture"] = None
            state["session"] = None
            state["stop_event"] = None
            pid_path = pid_file_path()
            if pid_path.is_file():
                try:
                    if pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                        pid_path.unlink(missing_ok=True)
                except OSError:
                    pass
            GLib.idle_add(start_btn.set_label, "Start Narrating")
            GLib.idle_add(start_btn.set_sensitive, True)
            GLib.idle_add(read_btn.set_sensitive, False)
            set_status("Stopped.")

        def start_session() -> None:
            assert speaker is not None and ocr is not None
            start_btn.set_sensitive(False)
            set_status("Select the Journeys in Middle-earth window (or monitor)...")

            def _worker() -> None:
                try:
                    cap = create_capture(cfg.capture)
                    cap.start()

                    stop_ev = threading.Event()
                    sess = ReaderSession(
                        cfg,
                        cap,
                        ocr,
                        speaker,
                        debug_save=debug_save,
                        verbose=verbose,
                        on_text=set_preview,
                    )
                    state["capture"] = cap
                    state["session"] = sess
                    state["stop_event"] = stop_ev
                    state["running"] = True

                    # Write PID so keyboard shortcut `--trigger-now` (SIGUSR1) finds us
                    pid_file_path().write_text(str(os.getpid()), encoding="utf-8")

                    GLib.idle_add(start_btn.set_label, "Stop Narrating")
                    GLib.idle_add(start_btn.set_sensitive, True)
                    GLib.idle_add(read_btn.set_sensitive, True)

                    if discover_evdev_devices():
                        trigger_code = resolve_input_code(cfg.trigger.button)
                        exit_code = (
                            resolve_input_code(cfg.trigger.exit_key)
                            if cfg.trigger.exit_key
                            else None
                        )
                        set_status(
                            f"Listening! Right-click in-game to narrate (F9 stops, delay {cfg.trigger.delay_seconds:.1f}s)."
                        )

                        def _evdev_bg() -> None:
                            try:
                                run_evdev_loop(
                                    trigger_code=trigger_code,
                                    exit_code=exit_code,
                                    on_trigger=sess.schedule_read,
                                    stop_event=stop_ev,
                                )
                            finally:
                                if state["running"]:
                                    stop_session()

                        t = threading.Thread(target=_evdev_bg, daemon=True)
                        state["evdev_thread"] = t
                        t.start()
                    else:
                        set_status(
                            "Connected to window! Click 'Read Now' or trigger your desktop shortcut."
                        )
                except CaptureError as exc:
                    set_status(f"Capture cancelled or failed: {exc}")
                    GLib.idle_add(start_btn.set_sensitive, True)
                except Exception as exc:
                    traceback.print_exc(file=sys.stderr)
                    set_status(f"Unexpected error: {exc}")
                    GLib.idle_add(start_btn.set_sensitive, True)

            threading.Thread(target=_worker, daemon=True).start()

        def _on_start_clicked(_btn: Any) -> None:
            if state["running"]:
                stop_session()
            else:
                start_session()

        def _on_read_clicked(_btn: Any) -> None:
            sess = state["session"]
            if sess is not None:
                sess.schedule_read(delay=0.0)

        def _on_stop_voice(_btn: Any) -> None:
            if speaker is not None:
                speaker.stop()

        def _on_test_voice(_btn: Any) -> None:
            if speaker is not None:
                set_preview(SAMPLE_LINE)
                speaker.speak(SAMPLE_LINE)

        start_btn.connect("clicked", _on_start_clicked)
        read_btn.connect("clicked", _on_read_clicked)
        stop_voice_btn.connect("clicked", _on_stop_voice)
        test_btn.connect("clicked", _on_test_voice)

        def _on_close(*_args: Any) -> bool:
            stop_session()
            return False

        if gtk_major == 4:
            win.connect("close-request", _on_close)
            win.present()
        else:
            win.connect("delete-event", _on_close)
            win.show_all()
        return win

    app = Gtk.Application(application_id="io.github.schnorbert.JimeReader")
    app.connect("activate", _build_window)
    return int(app.run([]))
