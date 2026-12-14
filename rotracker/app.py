"""Windows app shell: single-instance mutex, dialogs, pywebview window and pystray tray icon.

Windows (built .exe) only. Never imported on WSL or in tests; the OS-independent logic lives in
appcore.AppController. This is the only module that imports pywebview / pystray.
"""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

from . import __version__, jobs
from .api import http_get
from .appcore import AppController, launched_from_temp, notify_existing, read_app_json, write_app_json
from .fetch import now_jst
from .jobloop import JobLoop
from .logsetup import capture_app_logs
from .mutexes import APP, SETUP, WinMutexes
from .paths import AppPaths
from .registrations import OsBackend
from .server import make_server
from .settings import SettingsStore
from .updater import (
    MSG_UPDATING_APP, Updater, http_download, http_get_json, install_kind, update_source,
)

log = logging.getLogger("rotracker")

TITLE = "RO Market Tracker"
MUTEX_NAME = APP
TRAY_NAME = "ROMarketTracker"
ERROR_ALREADY_EXISTS = 183

MSG_FROM_ZIP = (
    "zip の中から開かれています。zip を「すべて展開」してから、展開したフォルダの "
    "ROMarketTracker.exe を開いてください。"
)
MSG_NO_WEBVIEW2 = (
    "画面の表示に必要な Microsoft Edge WebView2 ランタイムが見つかりません。"
    "https://developer.microsoft.com/microsoft-edge/webview2/ から入れてから、もう一度開いてください。"
)
MSG_ALREADY_RUNNING = "RO Market Trackerはすでに起動しています。タスクトレイを確かめてください。"

MB_OK = 0x0
MB_ICONERROR = 0x10
MB_ICONWARNING = 0x30
MB_ICONINFORMATION = 0x40
MB_SETFOREGROUND = 0x10000

# pywebview's own minimum window size (6.2.1 create_window min_size default, webview/__init__.py:321);
# a minimized window reports a tiny size through `resized`, which must not be remembered.
_MIN_W, _MIN_H = 200, 100

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.GetLongPathNameW.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
_kernel32.GetLongPathNameW.restype = wintypes.DWORD

SM_CXSMICON, SM_CYSMICON = 49, 50
SM_SHUTTINGDOWN = 0x2000
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x10

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
_user32.GetSystemMetrics.restype = ctypes.c_int
_user32.LoadImageW.argtypes = (wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                               ctypes.c_int, ctypes.c_int, wintypes.UINT)
_user32.LoadImageW.restype = wintypes.HANDLE


def _message(text: str, icon: int) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, MB_OK | icon | MB_SETFOREGROUND)


def _long_path(p: str) -> str:
    """Expand 8.3 short names (e.g. TEMP=C:\\Users\\TARO~1\\...). Returns `p` on any failure."""
    try:
        n = _kernel32.GetLongPathNameW(p, None, 0)
        if n == 0:
            return p
        buf = ctypes.create_unicode_buffer(n)
        r = _kernel32.GetLongPathNameW(p, buf, n)
        if r == 0 or r >= n:
            return p
        return buf.value
    except Exception:
        return p


def _post_show(port: int) -> bool:
    """Ask the running instance to bring its window to the front."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/app/show",
        data=b"{}",
        method="POST",
        headers={"X-RO-Tracker": "1", "Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
    with opener.open(req, timeout=5) as resp:
        return resp.status == 200


def _allow_foreground(app_json: Path) -> None:
    data = read_app_json(app_json)
    pid = data.get("pid") if data else None
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
        ctypes.windll.user32.AllowSetForegroundWindow(pid)


def _in_thread(name: str, func) -> None:
    def target():
        try:
            func()
        except Exception:
            log.exception("%s failed", name)

    threading.Thread(target=target, name=name, daemon=True).start()


class _WindowState:
    """Window state tracked from pywebview's minimized / maximized / restored events.

    WindowState is never read from a worker thread; these events are the only source.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._state = "normal"  # "normal" | "min" | "max"
        self._before_min = "normal"

    def on_minimized(self) -> None:
        with self._lock:
            if self._state != "min":
                self._before_min = self._state
            self._state = "min"

    def on_maximized(self) -> None:
        with self._lock:
            self._state = "max"

    def on_restored(self) -> None:
        with self._lock:
            self._state = "normal"

    def get(self) -> tuple[str, str]:
        """(state, state before the last minimize)."""
        with self._lock:
            return self._state, self._before_min


class _WindowPort:
    """appcore.WindowPort over a pywebview Window.

    All run on short-lived threads: hide() is called from the closing handler, during which
    the WinForms GUI thread waits for the handler, so a direct call would deadlock; show() may be
    called from an HTTP request (/api/app/show), which should answer at once; destroy() is called
    from the tray menu, whose thread must not wait up to 20 s for pywebview.
    """

    def __init__(self, window, state: _WindowState):
        self._w = window
        self._state = state

    def show(self) -> None:
        def _show():
            self._w.show()
            state, before_min = self._state.get()
            if state == "min":  # only un-minimize; never reset a maximized window
                if before_min == "max":
                    self._w.maximize()
                else:
                    self._w.restore()
            # A window hidden in the tray for hours shows old data: have the page read it again.
            # evaluate_js waits for the page to be ready (6.2.1 window.py:436), fine on this thread.
            try:
                self._w.evaluate_js("window.roReload && window.roReload()")
            except Exception:
                log.warning("cannot ask the page to reload", exc_info=True)

        _in_thread("window-show", _show)

    def hide(self) -> None:
        _in_thread("window-hide", self._w.hide)

    def destroy(self) -> None:
        _in_thread("window-destroy", self._w.destroy)


class _TrayPort:
    """appcore.TrayPort over a pystray Icon."""

    def __init__(self, icon):
        self._icon = icon

    def start(self) -> None:
        self._icon.run_detached()

    def stop(self) -> None:
        self._icon.stop()


def _icon_path() -> Path:
    # A function, not a constant: sys._MEIPASS exists only in the built .exe.
    return Path(sys._MEIPASS) / "icon.ico"  # bundled by the PyInstaller spec (datas)


def _icon_image():
    from PIL import Image

    return Image.open(_icon_path())


# setup must outlive the app (it waits for the app's mutex to go away, then replaces the files):
# its own process group, no console, and out of any job the app runs in (a job may kill its
# processes when the app exits).
_DETACHED = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
_BREAKAWAY = subprocess.CREATE_BREAKAWAY_FROM_JOB


def _launch_setup(setup: Path, args: list[str]) -> None:
    """appcore launch hook. Raises OSError when setup cannot start (appcore reports it)."""
    cmd = [str(setup), *args]
    try:
        subprocess.Popen(cmd, creationflags=_DETACHED | _BREAKAWAY, close_fds=True)
    except OSError:
        # The job the app runs in does not allow breakaway: start setup inside it instead.
        log.warning("update: cannot start setup outside the job; retrying inside it", exc_info=True)
        subprocess.Popen(cmd, creationflags=_DETACHED, close_fds=True)


def _small_icon_handle() -> int | None:
    """HICON of icon.ico at the small-icon size (16 px at 100%, 20 at 125%, 24 at 150%), so Windows
    picks the frame drawn for that size. None on failure (logged); the caller then falls back."""
    try:
        cx = _user32.GetSystemMetrics(SM_CXSMICON)
        cy = _user32.GetSystemMetrics(SM_CYSMICON)
        if cx <= 0 or cy <= 0:  # GetSystemMetrics returns 0 on failure, with no error code
            log.warning("GetSystemMetrics gave a small-icon size of %dx%d; tray uses pystray's icon", cx, cy)
            return None
        handle = _user32.LoadImageW(None, str(_icon_path()), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
        if not handle:
            log.warning("LoadImageW(icon.ico, %dx%d) failed (error %d); tray uses pystray's icon",
                        cx, cy, ctypes.get_last_error())
            return None
        return handle
    except Exception:
        log.warning("loading the small tray icon failed; tray uses pystray's icon", exc_info=True)
        return None


def run(minimized: bool, paths: AppPaths) -> int:
    capture_app_logs()  # before importing pywebview, so it adds no stderr handler of its own
    if launched_from_temp(sys.executable, os.environ, longpath=_long_path):
        _message(MSG_FROM_ZIP, MB_ICONWARNING)
        return 1

    mutex = _kernel32.CreateMutexW(None, False, MUTEX_NAME)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    controller: AppController | None = None
    server = None
    try:
        if already:
            _allow_foreground(paths.app_json)
            if notify_existing(paths.app_json, _post_show):
                return 0
            _message(MSG_ALREADY_RUNNING, MB_ICONINFORMATION)
            return 1
        if not mutex:
            log.warning("CreateMutexW failed (error %d); continuing without single-instance lock",
                        ctypes.get_last_error())
        # Checked after taking the app mutex, so a setup starting now either sees ours or was
        # already seen here. setup is replacing the files: do not start on top of it.
        mutexes = WinMutexes()
        if mutexes.exists(SETUP):
            _message(MSG_UPDATING_APP, MB_ICONINFORMATION)
            return 1

        import pystray
        import webview

        # pywebview 6.2.1 makes the process DPI-aware only inside webview.start()
        # (platforms/winforms.py:677-678), but the tray is created earlier, in controller.startup().
        # Same call, made sooner, so GetSystemMetrics(SM_CXSMICON) follows the display scale.
        ctypes.windll.user32.SetProcessDPIAware()

        class TrayIcon(pystray.Icon):
            # Overrides pystray 0.19.5 _win32.Icon._assert_icon_handle, which re-saves the image as an
            # ICO made from one 256 px frame and loads it at the large-icon size, so the 16 px frame
            # drawn for the tray was never used. Check this when the pystray pin moves.
            # pystray still frees the handle (_release_icon, from __del__ and _update_icon).
            def _assert_icon_handle(self):
                if self._icon_handle:
                    return
                handle = _small_icon_handle()
                if handle is None:
                    super()._assert_icon_handle()
                else:
                    self._icon_handle = handle

        paths.data_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(paths.settings)
        loop = JobLoop(lambda: jobs.run_job_logged(paths.db, get=http_get, sleep=time.sleep, now=now_jst))

        def make_tray() -> _TrayPort:
            menu = pystray.Menu(
                pystray.MenuItem("開く", lambda: controller.show(), default=True),
                pystray.MenuItem("今すぐ取得", lambda: loop.run_now()),
                pystray.MenuItem("終了", lambda: controller.quit()),
            )
            return _TrayPort(TrayIcon(TRAY_NAME, _icon_image(), TITLE, menu))

        url, allow_http = update_source(os.environ)
        updater = Updater(
            current=__version__, kind=install_kind(Path(sys.executable)),
            updates_dir=paths.updates_dir, log_dir=paths.log_dir, url=url, allow_http=allow_http,
            get_json=lambda u: http_get_json(u, __version__), download=http_download, now=now_jst,
        )
        controller = AppController(
            paths, store, OsBackend(), exe=sys.executable, loop=loop,
            make_tray=make_tray, open_dir=os.startfile,
            # mutexes is required for the updates: without it the "fetch running" guard is skipped.
            updater=updater, mutexes=mutexes, launch=_launch_setup,
            open_url=os.startfile,  # appcore turns an OSError into "not opened"
        )
        show = controller.startup(minimized)

        srv = make_server(paths.db, 0, hooks=controller.hooks())
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, name="http", daemon=True).start()
        server = srv  # only once serving: shutdown() would wait forever on a server never started
        log.info("app serving at http://127.0.0.1:%d/", port)

        width, height = store.load().window_size
        window = webview.create_window(
            TITLE, f"http://127.0.0.1:{port}/", width=width, height=height, hidden=not show,
        )
        size = [width, height]
        state = _WindowState()

        def on_resized(width, height):
            # pywebview 6.x (WinForms) calls this with the form's size in logical pixels (Width and
            # Height divided by the DPI scale, 6.2.1 winforms.py:435-438), the unit create_window
            # takes. Remember only the normal size: not a maximized one, and not the tiny size of a
            # minimized window.
            if state.get()[0] == "max":
                return
            if width >= _MIN_W and height >= _MIN_H:
                size[0], size[1] = width, height

        def on_closing():
            # Runs on the WinForms GUI thread, which waits for it: touch no window method or property.
            try:
                store.update(window_size=(size[0], size[1]))
            except Exception:
                log.exception("cannot save window size")
            if controller.on_closing():
                return False  # pywebview: a closing handler returning False cancels the close
            return True

        def on_form_closing(sender, args):
            # Runs after pywebview's own FormClosing handler, which cancels the close when on_closing
            # returned False and cannot see why the form closes. Sign-out, shutdown and Task Manager
            # must not be refused ("this app is preventing sign-out"): quit instead.
            from webview.platforms.winforms import WinForms  # System.Windows.Forms, loaded by now

            reasons = (WinForms.CloseReason.WindowsShutDown, WinForms.CloseReason.TaskManagerClosing)
            if args.CloseReason in reasons:
                controller.quitting = True
                controller.system_exit = True  # no install on exit: Windows is ending the session
                args.Cancel = False

        def on_before_show(window):
            # On the GUI thread, just after pywebview built the form (6.2.1 winforms.py:773-775) and
            # attached its own FormClosing handler in the form's constructor (winforms.py:304).
            # WinForms calls handlers in the order they were added, so this one runs last.
            window.native.FormClosing += on_form_closing

        window.events.minimized += state.on_minimized
        window.events.maximized += state.on_maximized
        window.events.restored += state.on_restored
        window.events.resized += on_resized
        window.events.closing += on_closing
        window.events.before_show += on_before_show
        controller.window = _WindowPort(window, state)
        if controller.quitting:
            # Quit from the tray before the GUI loop: pywebview's destroy() cannot work before start().
            return 0
        # Only now: a second instance's /api/app/show must find controller.window set.
        write_app_json(paths.app_json, port, os.getpid())

        try:
            # With gui="edgechromium" and no WebView2 runtime, pywebview 6.x silently falls back to
            # MSHTML instead of raising, so check its renderer choice first.
            from webview.platforms import winforms

            if not winforms.is_chromium:
                raise RuntimeError("WebView2 runtime not found (pywebview would fall back to MSHTML)")
            # private_mode=True would put the WebView2 profile in a temp folder that is left behind
            # whenever the app is killed; keep one fixed profile in the data folder instead.
            webview.start(gui="edgechromium", private_mode=False,
                          storage_path=str(paths.data_dir / "webview"))
        except Exception:
            log.exception("cannot start the window")
            _message(MSG_NO_WEBVIEW2, MB_ICONERROR)
            return 1
        return 0
    except Exception:
        log.exception("app failed")
        raise
    finally:
        if controller is not None:
            controller.shutdown()
        if server is not None:
            server.shutdown()
            server.server_close()
        if controller is not None:
            # After the loops and the server stopped (nothing fetches or clicks "update" any more)
            # and before the app mutex closes: setup waits for that mutex to go away, so starting it
            # first is safe. Never raises.
            # on_form_closing sees a session end only when the window is closed by it (not when the
            # loop ends some other way): ask Windows directly too. Setup started while the session
            # ends would be killed halfway.
            try:
                if _user32.GetSystemMetrics(SM_SHUTTINGDOWN):
                    controller.system_exit = True
            except Exception:
                log.exception("cannot read SM_SHUTTINGDOWN")
            controller.final_install()
        if mutex:
            _kernel32.CloseHandle(mutex)
