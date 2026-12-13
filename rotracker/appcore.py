"""OS-independent app controller: startup, mode switching, close and quit.

No GUI or Windows imports here; app.py supplies the window, tray and OS pieces.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Callable, Mapping, Protocol

from .jobloop import JobLoop
from .paths import AppPaths
from .registrations import Backend, reconcile, switch
from .server import AppHooks
from .settings import SettingsStore

MSG_SHUTTING_DOWN = "設定を変えられませんでした: 終了中です"


class WindowPort(Protocol):
    def show(self) -> None: ...
    def hide(self) -> None: ...
    def destroy(self) -> None: ...


class TrayPort(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...


class AppController:
    def __init__(
        self,
        paths: AppPaths,
        store: SettingsStore,
        backend: Backend,
        exe: str,
        loop: JobLoop,
        make_tray: Callable[[], TrayPort],
        open_dir: Callable[[Path], None],
    ):
        self.paths = paths
        self.store = store
        self.backend = backend
        self.exe = exe
        self.loop = loop
        self.make_tray = make_tray
        self.open_dir = open_dir
        self.window: WindowPort | None = None
        self.warnings: list[str] = []
        self.quitting = False
        self._tray: TrayPort | None = None
        self._lock = threading.RLock()
        self._shut_down = False  # set first in shutdown(): no loop or tray may start after it

    def startup(self, minimized: bool) -> bool:
        """Returns True when the window should be shown."""
        with self._lock:
            s = self.store.load()
            self.warnings = list(reconcile(self.backend, s.mode, s.autostart, self.exe))
            if s.mode != "tray":
                minimized = False
            self._apply_runtime(s.mode)
            return not minimized

    def _apply_runtime(self, mode: str) -> None:
        if self._shut_down:
            return
        if mode in ("tray", "manual"):
            self.loop.start()
        elif self.loop.running:
            self.loop.stop()
        if mode == "tray":
            if self._tray is None:
                tray = self.make_tray()
                tray.start()
                self._tray = tray
        elif self._tray is not None:
            tray, self._tray = self._tray, None
            tray.stop()

    def _set_settings(self, mode: str, autostart: bool) -> dict:
        with self._lock:
            if self._shut_down:
                return {"ok": False, "error": MSG_SHUTTING_DOWN, "warnings": []}
            try:
                r = switch(self.backend, self.store, mode, autostart, self.exe)
            except ValueError as e:
                return {"ok": False, "error": str(e), "warnings": []}
            if r.ok:
                self._apply_runtime(mode)
                # A switch reconciles every registration again, so its warnings replace the old ones.
                self.warnings = list(r.warnings)
            return {"ok": r.ok, "error": r.error, "warnings": list(r.warnings)}

    def _get_settings(self) -> dict:
        with self._lock:
            s = self.store.load()
            return {
                "mode": s.mode,
                "autostart": s.autostart,
                "data_dir": str(self.paths.data_dir),
                "warnings": list(self.warnings),
            }

    def show(self) -> None:
        w = self.window
        if w is not None:
            w.show()

    def hooks(self) -> AppHooks:
        return AppHooks(
            fetch_mode=lambda: self.store.load().mode,
            get_settings=self._get_settings,
            set_settings=self._set_settings,
            show=self.show,
            open_data_dir=lambda: self.open_dir(self.paths.data_dir),
        )

    def on_closing(self) -> bool:
        """True cancels the close."""
        if not self.quitting and self.store.load().mode == "tray" and self.window is not None:
            self.window.hide()
            return True
        return False

    def quit(self) -> None:
        self.quitting = True
        w = self.window
        if w is not None:
            w.destroy()

    def shutdown(self) -> None:
        self._shut_down = True
        with self._lock:
            self.loop.stop()
            tray, self._tray = self._tray, None
            if tray is not None:
                tray.stop()
        try:
            self.paths.app_json.unlink()
        except OSError:
            pass


def write_app_json(path: Path, port: int, pid: int) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"port": port, "pid": pid}), encoding="utf-8")
    os.replace(tmp, path)


def read_app_json(path: Path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    port = data.get("port")
    if not isinstance(port, int) or isinstance(port, bool):
        return None
    return data


def notify_existing(path: Path, post: Callable[[int], bool]) -> bool:
    data = read_app_json(path)
    if data is None:
        return False
    try:
        return bool(post(data["port"]))
    except Exception:
        return False


def launched_from_temp(
    exe: str, env: Mapping[str, str], longpath: Callable[[str], str] = lambda p: p
) -> bool:
    def norm(p: str) -> str:
        return longpath(p).lower().replace("/", "\\").rstrip("\\")

    target = norm(exe)
    for key in ("TEMP", "TMP"):
        base = env.get(key)
        if base and target.startswith(norm(base) + "\\"):
            return True
    return False
