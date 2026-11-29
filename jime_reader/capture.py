"""Screen capture backends for Linux (GNOME/KDE Wayland PipeWire, wlroots grim, X11)."""

from __future__ import annotations

from abc import ABC, abstractmethod
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import uuid
from typing import Any

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]

from .config import CaptureConfig, config_dir
from .ocr import RawRGBFrame


class CaptureError(RuntimeError):
    """Raised when screen capture cannot be initialized or fails."""


class ScreenCapture(ABC):
    """Base interface for screen capture backends."""

    @abstractmethod
    def start(self) -> None:
        """Initialize the capture backend (may prompt user on Wayland portal)."""

    @abstractmethod
    def grab(self) -> Image.Image:
        """Return the current full frame as a PIL RGB Image."""

    @abstractmethod
    def close(self) -> None:
        """Release any open streams, file descriptors, or sessions."""

    def __enter__(self) -> ScreenCapture:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class PipeWirePortalCapture(ScreenCapture):
    """Wayland-native capture via xdg-desktop-portal ScreenCast + GStreamer pipewiresrc.

    Prompts the user once (unless a restore token is cached) to choose the game
    window or monitor, then streams frames silently with near-zero idle CPU.
    """

    PORTAL_BUS = "org.freedesktop.portal.Desktop"
    PORTAL_PATH = "/org/freedesktop/portal/desktop"
    SCREENCAST_IFACE = "org.freedesktop.portal.ScreenCast"
    REQUEST_IFACE = "org.freedesktop.portal.Request"
    SESSION_IFACE = "org.freedesktop.portal.Session"

    def __init__(self, persist_token: bool = True) -> None:
        self._persist_token = persist_token
        self._token_path = config_dir() / "portal_restore_token"
        self._conn: Any = None
        self._main_context: Any = None
        self._loop: Any = None
        self._loop_thread: threading.Thread | None = None
        self._session_handle: str | None = None
        self._pw_fd: int | None = None
        self._pipeline: Any = None
        self._latest_sample: Any = None
        self._sample_lock = threading.Lock()
        self._first_frame = threading.Event()

    def _load_restore_token(self) -> str | None:
        if not self._persist_token or not self._token_path.is_file():
            return None
        token = self._token_path.read_text(encoding="utf-8").strip()
        return token or None

    def _save_restore_token(self, token: str) -> None:
        if not self._persist_token or not token:
            return
        self._token_path.parent.mkdir(parents=True, exist_ok=True)
        self._token_path.write_text(token, encoding="utf-8")

    def _clear_restore_token(self) -> None:
        if self._token_path.is_file():
            self._token_path.unlink(missing_ok=True)

    def _make_request_path(self, token: str) -> str:
        sender = self._conn.get_unique_name().lstrip(":").replace(".", "_")
        return f"/org/freedesktop/portal/desktop/request/{sender}/{token}"

    def _call_portal(
        self,
        method: str,
        signature: str,
        args: tuple[Any, ...],
        token: str,
        timeout: float = 120.0,
    ) -> dict[str, Any]:
        from gi.repository import Gio, GLib

        req_path = self._make_request_path(token)
        done = threading.Event()
        outcome: dict[str, Any] = {}

        def _on_response(
            _conn: Any,
            _sender: str,
            _obj_path: str,
            _iface: str,
            _signal: str,
            params: Any,
        ) -> None:
            response_code, results = params.unpack()
            outcome["code"] = response_code
            outcome["results"] = results
            done.set()

        sub_holder: list[int] = []
        sub_ready = threading.Event()

        def _do_subscribe() -> bool:
            sub_holder.append(
                self._conn.signal_subscribe(
                    self.PORTAL_BUS,
                    self.REQUEST_IFACE,
                    "Response",
                    req_path,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    _on_response,
                )
            )
            sub_ready.set()
            return False

        src = GLib.Idle()
        src.set_callback(lambda *_: _do_subscribe())
        src.attach(self._main_context)
        if not sub_ready.wait(timeout=5.0) or not sub_holder:
            raise CaptureError(f"Failed to subscribe to portal response for {method}")
        sub_id = sub_holder[0]

        try:
            try:
                self._conn.call_sync(
                    self.PORTAL_BUS,
                    self.PORTAL_PATH,
                    self.SCREENCAST_IFACE,
                    method,
                    GLib.Variant(signature, args),
                    None,
                    Gio.DBusCallFlags.NONE,
                    -1,
                    None,
                )
            except Exception as exc:
                raise CaptureError(f"Portal D-Bus call {method} failed: {exc}") from exc

            if not done.wait(timeout):
                raise CaptureError(f"Timed out waiting for portal response to {method}")
        finally:
            self._conn.signal_unsubscribe(sub_id)

        if outcome.get("code") != 0:
            raise CaptureError(
                f"ScreenCast portal {method} was cancelled or denied (code={outcome.get('code')})"
            )
        return outcome.get("results", {})

    def _open_portal_session(self, restore_token: str | None) -> tuple[str, int, int]:
        from gi.repository import Gio, GLib

        tok_create = f"jime_create_{uuid.uuid4().hex[:8]}"
        sess_tok = f"jime_sess_{uuid.uuid4().hex[:8]}"
        res = self._call_portal(
            "CreateSession",
            "(a{sv})",
            (
                {
                    "handle_token": GLib.Variant("s", tok_create),
                    "session_handle_token": GLib.Variant("s", sess_tok),
                },
            ),
            tok_create,
        )
        session_handle = res.get("session_handle")
        if not session_handle:
            raise CaptureError("ScreenCast portal did not return a session_handle")

        tok_select = f"jime_select_{uuid.uuid4().hex[:8]}"
        select_opts: dict[str, Any] = {
            "handle_token": GLib.Variant("s", tok_select),
            "types": GLib.Variant("u", 1 | 2),  # 1 = Monitor, 2 = Window
            "multiple": GLib.Variant("b", False),
            "cursor_mode": GLib.Variant("u", 1),  # 1 = Hidden (cleaner OCR)
        }
        if self._persist_token:
            select_opts["persist_mode"] = GLib.Variant("u", 2)
        if restore_token:
            select_opts["restore_token"] = GLib.Variant("s", restore_token)

        self._call_portal(
            "SelectSources",
            "(oa{sv})",
            (session_handle, select_opts),
            tok_select,
        )

        tok_start = f"jime_start_{uuid.uuid4().hex[:8]}"
        start_res = self._call_portal(
            "Start",
            "(osa{sv})",
            (session_handle, "", {"handle_token": GLib.Variant("s", tok_start)}),
            tok_start,
        )

        new_token = start_res.get("restore_token")
        if isinstance(new_token, str) and new_token:
            self._save_restore_token(new_token)

        streams = start_res.get("streams") or []
        if not streams:
            raise CaptureError("ScreenCast portal returned no PipeWire streams")
        node_id = int(streams[0][0])

        ret, out_fds = self._conn.call_with_unix_fd_list_sync(
            self.PORTAL_BUS,
            self.PORTAL_PATH,
            self.SCREENCAST_IFACE,
            "OpenPipeWireRemote",
            GLib.Variant("(oa{sv})", (session_handle, {})),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
        )
        if out_fds is None:
            raise CaptureError("OpenPipeWireRemote did not return a PipeWire file descriptor")
        fd_index = int(ret.unpack()[0])
        pw_fd = int(out_fds.steal_fd(fd_index))
        return session_handle, node_id, pw_fd

    def start(self) -> None:
        try:
            import gi

            gi.require_version("Gst", "1.0")
            from gi.repository import Gio, GLib, Gst
        except Exception as exc:
            raise CaptureError(
                "PyGObject and GStreamer 1.0 are required for Wayland PipeWire capture.\n"
                "On Fedora: sudo dnf install python3-gobject gstreamer1-plugins-base pipewire-gstreamer"
            ) from exc

        Gst.init(None)
        if Gst.ElementFactory.find("pipewiresrc") is None:
            raise CaptureError(
                "GStreamer element 'pipewiresrc' is missing.\n"
                "On Fedora: sudo dnf install pipewire-gstreamer"
            )

        self._main_context = GLib.MainContext.new()
        self._loop = GLib.MainLoop(self._main_context)
        loop_ready = threading.Event()

        def _run_loop() -> None:
            self._main_context.push_thread_default()
            try:
                src = GLib.Idle()
                src.set_callback(lambda *_: (loop_ready.set(), False)[1])
                src.attach(self._main_context)
                self._loop.run()
            finally:
                self._main_context.pop_thread_default()

        self._loop_thread = threading.Thread(target=_run_loop, daemon=True)
        self._loop_thread.start()
        loop_ready.wait(timeout=5.0)

        self._conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        token = self._load_restore_token()
        try:
            self._session_handle, node_id, self._pw_fd = self._open_portal_session(token)
        except CaptureError:
            if token:
                # Cached token may be stale/revoked; clear and retry interactively once.
                self._clear_restore_token()
                self._session_handle, node_id, self._pw_fd = self._open_portal_session(None)
            else:
                self.close()
                raise

        pipeline_desc = (
            f"pipewiresrc fd={self._pw_fd} path={node_id} do-timestamp=true keepalive-time=1000 "
            "! videoconvert "
            "! video/x-raw,format=RGBx "
            "! appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false enable-last-sample=true"
        )
        self._pipeline = Gst.parse_launch(pipeline_desc)
        sink = self._pipeline.get_by_name("sink")
        sink.connect("new-sample", self._on_new_sample, Gst)

        state_ret = self._pipeline.set_state(Gst.State.PLAYING)
        if state_ret == Gst.StateChangeReturn.FAILURE:
            self.close()
            raise CaptureError("Failed to start GStreamer PipeWire pipeline")

        bus = self._pipeline.get_bus()
        deadline = 10.0
        step = 0.2
        waited = 0.0
        while not self._first_frame.wait(timeout=step):
            waited += step
            msg = bus.pop_filtered(Gst.MessageType.ERROR) if bus is not None else None
            if msg is not None:
                err, debug = msg.parse_error()
                self.close()
                raise CaptureError(f"GStreamer PipeWire error: {err.message} ({debug or ''})")
            if waited >= deadline:
                self.close()
                raise CaptureError(
                    "Timed out waiting for the first video frame from PipeWire ScreenCast"
                )

    def _on_new_sample(self, sink: Any, gst_mod: Any) -> Any:
        sample = sink.emit("pull-sample")
        if sample is not None:
            with self._sample_lock:
                self._latest_sample = sample
            self._first_frame.set()
        return gst_mod.FlowReturn.OK

    def grab(self) -> Image.Image:
        from gi.repository import Gst

        with self._sample_lock:
            sample = self._latest_sample
        if sample is None:
            raise CaptureError("No video frame available from PipeWire stream yet")

        caps = sample.get_caps()
        struct = caps.get_structure(0)
        width = int(struct.get_value("width"))
        height = int(struct.get_value("height"))

        buf = sample.get_buffer()
        ok, map_info = buf.map(Gst.MapFlags.READ)
        if not ok:
            raise CaptureError("Failed to map GStreamer video buffer")
        try:
            raw = bytes(map_info.data)
        finally:
            buf.unmap(map_info)

        expected = width * height * 4
        if len(raw) < expected:
            raise CaptureError(
                f"Unexpected frame buffer size: got {len(raw)} bytes for {width}x{height} RGBx"
            )
        stride = len(raw) // height
        if Image is not None:
            return Image.frombytes("RGB", (width, height), raw, "raw", "RGBX", stride, 1)
        return RawRGBFrame(width, height, raw, stride)

    def close(self) -> None:
        try:
            if self._pipeline is not None:
                from gi.repository import Gst

                self._pipeline.set_state(Gst.State.NULL)
                self._pipeline = None
        except Exception:
            pass

        if self._pw_fd is not None:
            try:
                os.close(self._pw_fd)
            except OSError:
                pass
            self._pw_fd = None

        if self._conn is not None and self._session_handle is not None:
            try:
                from gi.repository import Gio

                self._conn.call_sync(
                    self.PORTAL_BUS,
                    self._session_handle,
                    self.SESSION_IFACE,
                    "Close",
                    None,
                    None,
                    Gio.DBusCallFlags.NONE,
                    2000,
                    None,
                )
            except Exception:
                pass
            self._session_handle = None

        if self._loop is not None:
            try:
                self._loop.quit()
            except Exception:
                pass
            self._loop = None
            self._main_context = None


class GrimCapture(ScreenCapture):
    """Capture backend for wlroots Wayland compositors (Sway, Hyprland, River)."""

    def start(self) -> None:
        if shutil.which("grim") is None:
            raise CaptureError("grim is not installed (install via your package manager)")

    def grab(self) -> Image.Image:
        proc = subprocess.run(["grim", "-t", "png", "-"], capture_output=True, check=False)
        if proc.returncode != 0:
            raise CaptureError(f"grim failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
        return Image.open(io.BytesIO(proc.stdout)).convert("RGB")

    def close(self) -> None:
        pass


class X11Capture(ScreenCapture):
    """Capture backend for X11 sessions using maim, scrot, or ImageMagick import."""

    def __init__(self) -> None:
        self._tool: str | None = None

    def start(self) -> None:
        for tool in ("maim", "scrot", "import"):
            if shutil.which(tool):
                self._tool = tool
                return
        raise CaptureError(
            "No X11 screenshot tool found. Install one of: maim, scrot, or ImageMagick (import)."
        )

    def grab(self) -> Image.Image:
        if self._tool == "maim":
            proc = subprocess.run(["maim", "--format=png"], capture_output=True, check=False)
            if proc.returncode != 0:
                raise CaptureError(proc.stderr.decode("utf-8", "replace").strip())
            return Image.open(io.BytesIO(proc.stdout)).convert("RGB")

        if self._tool == "import":
            proc = subprocess.run(
                ["import", "-window", "root", "png:-"], capture_output=True, check=False
            )
            if proc.returncode != 0:
                raise CaptureError(proc.stderr.decode("utf-8", "replace").strip())
            return Image.open(io.BytesIO(proc.stdout)).convert("RGB")

        # scrot writes to a file reliably across versions
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run(["scrot", "-o", str(tmp_path)], capture_output=True, check=False)
            if proc.returncode != 0:
                raise CaptureError(proc.stderr.decode("utf-8", "replace").strip())
            with Image.open(tmp_path) as img:
                return img.convert("RGB")
        finally:
            tmp_path.unlink(missing_ok=True)

    def close(self) -> None:
        pass


def detect_capture_backend() -> str:
    session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    is_wayland = session_type == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
    if is_wayland:
        # Prefer grim on wlroots compositors when available; otherwise PipeWire portal (GNOME/KDE)
        is_wlroots = bool(
            os.environ.get("SWAYSOCK") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        )
        if is_wlroots and shutil.which("grim"):
            return "grim"
        return "pipewire"
    return "x11"


def create_capture(cfg: CaptureConfig) -> ScreenCapture:
    backend = cfg.backend.lower()
    if backend == "auto":
        backend = detect_capture_backend()

    if backend == "pipewire":
        return PipeWirePortalCapture(persist_token=cfg.persist_portal_token)
    if backend == "grim":
        return GrimCapture()
    if backend == "x11":
        return X11Capture()
    raise CaptureError(f"Unknown capture backend: {cfg.backend!r}")
