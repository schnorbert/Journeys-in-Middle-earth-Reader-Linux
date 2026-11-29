"""Input trigger backends: passive /dev/input (evdev), SIGUSR1 shortcut, and manual stdin."""

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import selectors
import signal
import struct
import sys
import threading

from .config import runtime_dir

# Linux input event constants (from linux/input-event-codes.h)
EV_KEY = 0x01
KEY_PRESS = 1

# Native struct input_event { struct timeval time; __u16 type; __u16 code; __s32 value; }
INPUT_EVENT_STRUCT = struct.Struct("llHHi")

NAMED_CODES: dict[str, int] = {
    "left_click": 272,     # BTN_LEFT
    "right_click": 273,    # BTN_RIGHT
    "middle_click": 274,   # BTN_MIDDLE
    "side_back": 275,      # BTN_SIDE
    "side_forward": 276,   # BTN_EXTRA
    "esc": 1,              # KEY_ESC
    "f8": 66,              # KEY_F8
    "f9": 67,              # KEY_F9
    "f10": 68,             # KEY_F10
    "f11": 87,             # KEY_F11
    "f12": 88,             # KEY_F12
    "pause": 119,          # KEY_PAUSE
}


def resolve_input_code(value: str | int) -> int:
    """Resolve a friendly button/key name or integer evdev code."""
    if isinstance(value, int):
        return value
    cleaned = str(value).strip().lower()
    if cleaned in NAMED_CODES:
        return NAMED_CODES[cleaned]
    try:
        return int(cleaned, 0)
    except ValueError as exc:
        valid = ", ".join(sorted(NAMED_CODES))
        raise ValueError(f"Unknown input code {value!r}. Use an integer or one of: {valid}") from exc


def pid_file_path() -> Path:
    return runtime_dir() / "jime-reader.pid"


def _device_supports_ev_key(event_name: str) -> bool:
    cap_path = Path("/sys/class/input") / event_name / "device" / "capabilities" / "ev"
    if not cap_path.is_file():
        return True
    try:
        # Bitmask may span multiple space-separated hex words; lowest word is last.
        parts = cap_path.read_text(encoding="utf-8").strip().split()
        if not parts:
            return True
        low_word = int(parts[-1], 16)
        return bool(low_word & (1 << EV_KEY))
    except Exception:
        return True


def discover_evdev_devices() -> list[Path]:
    """Return all readable /dev/input/event* devices that support key/button events."""
    dev_dir = Path("/dev/input")
    if not dev_dir.is_dir():
        return []

    def _sort_key(p: Path) -> tuple[int, str]:
        suffix = p.name.removeprefix("event")
        return (int(suffix) if suffix.isdigit() else 9999, p.name)

    readable: list[Path] = []
    for path in sorted(dev_dir.glob("event*"), key=_sort_key):
        if not os.access(path, os.R_OK):
            continue
        if _device_supports_ev_key(path.name):
            readable.append(path)
    return readable


def parse_input_events(data: bytes) -> list[tuple[int, int, int]]:
    """Parse raw Linux input_event bytes into a list of (ev_type, code, value)."""
    size = INPUT_EVENT_STRUCT.size
    events: list[tuple[int, int, int]] = []
    for offset in range(0, len(data) - (len(data) % size), size):
        _sec, _usec, ev_type, code, value = INPUT_EVENT_STRUCT.unpack_from(data, offset)
        events.append((ev_type, code, value))
    return events


def run_evdev_loop(
    trigger_code: int,
    exit_code: int | None,
    on_trigger: Callable[[], None],
    stop_event: threading.Event,
) -> None:
    """Passively monitor /dev/input/event* for trigger_code and optional exit_code.

    Never grabs devices (no EVIOCGRAB), so mouse clicks and keys pass through to
    the game identically to AutoHotkey's `~RButton`.
    """
    devices = discover_evdev_devices()
    if not devices:
        raise PermissionError(
            "No readable /dev/input/event* devices found.\n"
            "To enable global right-click listening on Wayland, add yourself to the 'input' group:\n"
            "  sudo usermod -aG input $USER\n"
            "Then log out and back in. (Or run with --trigger signal / --trigger manual.)"
        )

    sel = selectors.DefaultSelector()
    open_fds: list[int] = []
    try:
        for path in devices:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            open_fds.append(fd)
            sel.register(fd, selectors.EVENT_READ, data=path)

        if not open_fds:
            raise PermissionError("Could not open any /dev/input/event* devices for reading.")

        while not stop_event.is_set():
            ready = sel.select(timeout=0.25)
            for key, _mask in ready:
                fd = key.fileobj
                assert isinstance(fd, int)
                try:
                    chunk = os.read(fd, INPUT_EVENT_STRUCT.size * 64)
                except BlockingIOError:
                    continue
                except OSError:
                    sel.unregister(fd)
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    if fd in open_fds:
                        open_fds.remove(fd)
                    continue

                for ev_type, code, value in parse_input_events(chunk):
                    if ev_type != EV_KEY or value != KEY_PRESS:
                        continue
                    if exit_code is not None and code == exit_code:
                        stop_event.set()
                        return
                    if code == trigger_code:
                        on_trigger()
    finally:
        sel.close()
        for fd in open_fds:
            try:
                os.close(fd)
            except OSError:
                pass


def run_manual_loop(
    on_trigger: Callable[[], None],
    stop_event: threading.Event,
) -> None:
    """Trigger on Enter in the terminal (and also works alongside SIGUSR1)."""
    if not sys.stdin or not sys.stdin.isatty():
        while not stop_event.is_set():
            stop_event.wait(timeout=0.5)
        return

    sel = selectors.DefaultSelector()
    sel.register(sys.stdin, selectors.EVENT_READ)
    try:
        while not stop_event.is_set():
            if not sel.select(timeout=0.25):
                continue
            line = sys.stdin.readline()
            if line == "":  # EOF
                stop_event.set()
                return
            if line.strip().lower() in {"q", "quit", "exit"}:
                stop_event.set()
                return
            on_trigger()
    finally:
        sel.close()


def send_trigger_signal() -> int:
    """Send SIGUSR1 to a running jime-reader daemon. Returns the target PID."""
    pid_path = pid_file_path()
    if not pid_path.is_file():
        raise RuntimeError(
            f"No running jime-reader daemon found ({pid_path} does not exist). "
            "Start it first with: python3 -m jime_reader"
        )
    pid = int(pid_path.read_text(encoding="utf-8").strip())
    try:
        os.kill(pid, signal.SIGUSR1)
    except ProcessLookupError as exc:
        pid_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Stale PID file removed (process {pid} is no longer running)."
        ) from exc
    return pid
