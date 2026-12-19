"""OS-independent app controller: startup, mode switching, close and quit.

No GUI or Windows imports here; app.py supplies the window, tray and OS pieces.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Callable, Mapping, Protocol

from .jobloop import JobLoop
from .mutexes import FETCH, Mutexes
from .paths import AppPaths
from .registrations import Backend, reconcile, switch
from .server import AppHooks
from .settings import SettingsStore
from .updater import FIRST_DELAY, INTERVAL, MSG_BUSY, MSG_LAUNCH_FAILED, Updater, setup_args, url_allowed

log = logging.getLogger("rotracker")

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
        *,
        updater: Updater | None = None,
        mutexes: Mutexes | None = None,
        launch: Callable[[Path, list[str]], None] | None = None,
        open_url: Callable[[str], None] | None = None,
        make_update_loop: Callable[[Callable[[], object]], JobLoop] | None = None,
        start_thread: Callable[[Callable[[], None]], None] | None = None,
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
        # Updates: all None/inactive when `updater` is None.
        self.updater = updater
        self.mutexes = mutexes
        self.launch = launch
        self.open_url = open_url
        self.system_exit = False  # set by app.py when Windows ends the session
        self._install_launched = False  # set under _lock once a setup was started
        self._start_thread = start_thread or _start_daemon
        self._update_loop: JobLoop | None = None
        if updater is not None:
            if make_update_loop is None:
                make_update_loop = lambda f: JobLoop(f, first_delay=FIRST_DELAY, interval=INTERVAL)  # noqa: E731
            self._update_loop = make_update_loop(lambda: updater.check(False))

    def startup(self, minimized: bool) -> bool:
        """Returns True when the window should be shown."""
        with self._lock:
            s = self.store.load()
            self.warnings = list(reconcile(self.backend, s.mode, s.autostart, self.exe))
            if s.mode != "tray":
                minimized = False
            self._apply_runtime(s.mode)
            self._start_updates()
            return not minimized

    def _start_updates(self) -> None:
        if self._shut_down or self.updater is None:
            return
        try:
            self.updater.startup()
        except Exception:
            log.exception("update: startup failed")
        if self._update_loop is not None:
            self._update_loop.start()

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
        u = self.updater
        return AppHooks(
            fetch_mode=lambda: self.store.load().mode,
            get_settings=self._get_settings,
            set_settings=self._set_settings,
            show=self.show,
            open_data_dir=lambda: self.open_dir(self.paths.data_dir),
            open_about=self.open_about_page,
            update_status=u.status if u is not None else None,
            update_check=self.check_update if u is not None else None,
            update_install=self.install_update if u is not None else None,
            open_url=self.open_release_page if u is not None else None,
        )

    def open_about_page(self, url: str) -> bool:
        """Open a page linked from the settings panel; works without the updater."""
        if self.open_url is None:
            return False
        try:
            self.open_url(url)
        except Exception as e:
            log.warning("cannot open %s: %s", url, e)
            return False
        return True

    # ---- updates ----

    def _fetching(self) -> bool:
        return self.mutexes is not None and self.mutexes.exists(FETCH)

    def check_update(self) -> None:
        u = self.updater
        if u is None:
            return
        # Synchronously, so the status the caller reads next is already "checking".
        u.mark_checking()
        self._start_thread(lambda: _logged(lambda: u.check(True), "update: check failed"))

    def install_update(self) -> dict:
        """The "再起動して更新" button: start setup with /RELAUNCH=1, then quit."""
        u = self.updater
        with self._lock:
            # After shutdown() or at Windows session end, the app is leaving: never start setup.
            if (u is None or self.launch is None or self._install_launched
                    or self._shut_down or self.system_exit):
                return {"ok": False, "message": None}
            if self._fetching():
                return {"ok": False, "message": MSG_BUSY}
            try:
                path = u.prepare_install()   # re-verifies SHA-256
                if not isinstance(path, str):
                    log_file = u.log_path()
                    u.record_attempt(log_file)
            except Exception as e:
                log.warning("update: cannot prepare the install: %s", e)
                return {"ok": False, "message": MSG_LAUNCH_FAILED.format(e)}
            if not isinstance(path, str):
                try:
                    self.launch(path, setup_args(False, True, log_file))
                except Exception as e:
                    log.warning("update: cannot start %s: %s", path, e)
                    _logged(u.cancel_attempt, "update: cannot cancel the attempt")
                    return {"ok": False, "message": MSG_LAUNCH_FAILED.format(e)}
                self._install_launched = True
                log.info("update: started %s", path)
        if isinstance(path, str):
            # The re-verify failed and dropped the file: download it again now, as the message says.
            self.check_update()
            return {"ok": False, "message": path}
        # Outside the lock: destroy() may wait for the GUI thread, which takes _lock in shutdown().
        self.quit()
        return {"ok": True, "message": None}

    def final_install(self) -> None:
        """Called by app.py after shutdown(): install a ready update silently. Never raises."""
        try:
            self._final_install()
        except Exception:
            log.exception("update: install on exit failed")

    def _final_install(self) -> None:
        u = self.updater
        with self._lock:
            if u is None or self.launch is None or self._install_launched or self.system_exit:
                return
            if not u.auto_install_allowed() or self._fetching():
                return
            path = u.prepare_install()
            if isinstance(path, str):
                log.info("update: not installing on exit: %s", path)
                return
            log_file = u.log_path()
            u.record_attempt(log_file)
            try:
                self.launch(path, setup_args(True, False, log_file))
            except Exception as e:
                log.warning("update: cannot start %s on exit: %s", path, e)
                u.cancel_attempt()
                return
            self._install_launched = True
            log.info("update: started %s on exit", path)

    def open_release_page(self, url: object) -> bool:
        u = self.updater
        if u is None or self.open_url is None or not url_allowed(url, u.allow_http):
            return False
        try:
            self.open_url(url)
        except Exception as e:
            log.warning("update: cannot open %s: %s", url, e)
            return False
        return True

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
            if self._update_loop is not None:
                self._update_loop.stop()
            tray, self._tray = self._tray, None
            if tray is not None:
                tray.stop()
        try:
            self.paths.app_json.unlink()
        except OSError:
            pass


def _start_daemon(f: Callable[[], None]) -> None:
    threading.Thread(target=f, daemon=True, name="update-check").start()


def _logged(f: Callable[[], object], what: str) -> None:
    try:
        f()
    except Exception:
        log.exception(what)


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
