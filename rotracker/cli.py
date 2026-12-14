from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from rotracker.api import http_get
from rotracker.config import ConfigError
from rotracker.db import connect
from rotracker.fetch import now_jst
from rotracker.items import import_config_if_empty
from rotracker.jobs import run_job_logged
from rotracker.logsetup import setup_logging
from rotracker.mutexes import FETCH, Mutexes, WinMutexes, held_then_setup_absent
from rotracker.paths import AppPaths, app_paths, is_frozen
from rotracker.registrations import Backend, OsBackend, RegistrationError
from rotracker.server import make_server

log = logging.getLogger("rotracker")

APP_ONLY_MESSAGE = "アプリはビルドした .exe でだけ動きます。開発では serve を使ってください"


def _today() -> str:
    return datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d")


def _parser(paths: AppPaths | None = None) -> argparse.ArgumentParser:
    """No subcommand (optionally `--minimized`) starts the Windows app; fetch / serve as before."""
    if paths is None:
        paths = app_paths()
    p = argparse.ArgumentParser(prog="rotracker")
    p.add_argument("--minimized", action="store_true", help="start the app in the tray (built .exe only)")
    sub = p.add_subparsers(dest="command")
    s = sub.add_parser("fetch")
    s.add_argument("--config", type=Path, default=Path("config.yaml"))
    s.add_argument("--db", type=Path, default=paths.db)
    s.add_argument("--log-dir", type=Path, default=paths.log_dir)
    sub.add_parser("unregister", help="remove the scheduled task and startup entry (used by the uninstaller)")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--db", type=Path, default=paths.db)
    s.add_argument("--config", type=Path, default=Path("config.yaml"))
    s.add_argument("--log-dir", type=Path, default=paths.log_dir)
    return p


def _import_config(conn, config_path: Path, now: str) -> bool:
    """Import config.yaml into an empty item list; False on a config error (already reported)."""
    try:
        imported = import_config_if_empty(conn, config_path, now)
    except ConfigError as e:
        # Logged (not only printed) so a broken config is visible when run by the scheduler.
        log.error("config error: %s", e)
        if not log.handlers:
            print(f"config error: {e}", file=sys.stderr)
        return False
    if imported:
        log.info("imported %d items from %s", imported, config_path)
    return True


def _cmd_fetch(args, get, sleep, now, slot_kwargs, mutexes: Mutexes | None = None) -> int:
    if is_frozen():
        # Hold the fetch mutex first, then yield to a running setup (see held_then_setup_absent).
        mutexes = mutexes or WinMutexes()
        handle = held_then_setup_absent(mutexes, FETCH)
        if handle is False:
            log.info("setup is running; skip this fetch")
            return 0
        try:
            return _fetch(args, get, sleep, now, slot_kwargs)
        finally:
            mutexes.release(handle)
    return _fetch(args, get, sleep, now, slot_kwargs)


def _fetch(args, get, sleep, now, slot_kwargs) -> int:
    run_start = now()  # one clock reading: import time and job start (card prices are valued as of it)
    if not is_frozen():  # the .exe never reads config.yaml (and does not bundle PyYAML)
        conn = connect(args.db)
        try:
            if not _import_config(conn, args.config, run_start):
                return 2
        finally:
            conn.close()
    return run_job_logged(args.db, get=get, sleep=sleep, now=now, run_start=run_start, slot_kwargs=slot_kwargs)


def _cmd_serve(args, get, sleep, now, slot_kwargs) -> int:
    if not is_frozen():
        conn = connect(args.db)
        try:
            if not _import_config(conn, args.config, now()):
                return 2
        finally:
            conn.close()
    server = make_server(args.db, args.port, get=get, sleep=sleep, now=now, slot_kwargs=slot_kwargs)
    try:
        log.info("serving at http://127.0.0.1:%d/", server.server_address[1])
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("stopped")
    finally:
        server.server_close()
    return 0


def _cmd_unregister(paths: AppPaths, backend: Backend | None) -> int:
    """Remove both registrations; always try both, and leave settings.json alone."""
    if not is_frozen():
        print(APP_ONLY_MESSAGE, file=sys.stderr)
        return 2
    setup_logging(paths.log_dir, _today)
    backend = backend or OsBackend()
    failed = False
    for what, delete in (("task", backend.delete_task), ("run value", backend.delete_run)):
        try:
            delete()  # a missing registration is not an error for either backend
        except (RegistrationError, OSError) as e:
            log.error("could not remove the %s: %s", what, e)
            failed = True
    return 1 if failed else 0


def main(argv: list[str] | None = None, *, _get=None, _sleep=None, _now=None, _slot_kwargs=None,
         _mutexes: Mutexes | None = None, _backend: Backend | None = None) -> int:
    """Entry point. `_get` / `_sleep` / `_now` are test hooks replacing HTTP, waiting and the clock;
    `_mutexes` / `_backend` replace the Windows mutexes and the task / Run registrations."""
    paths = app_paths()
    args = _parser(paths).parse_args(argv)
    if args.command is None:
        # Source runs must not start the app: sys.executable would be python.exe, which would then be
        # registered as the task / startup entry (and the WSL task would be removed).
        if not is_frozen():
            print(APP_ONLY_MESSAGE, file=sys.stderr)
            return 2
        setup_logging(paths.log_dir, _today)
        from rotracker.app import run  # Windows only; imports pywebview / pystray

        return run(args.minimized, paths)
    if args.command == "unregister":
        return _cmd_unregister(paths, _backend)
    setup_logging(args.log_dir, _today)
    get, sleep, now = _get or http_get, _sleep or time.sleep, _now or now_jst
    if args.command == "serve":
        return _cmd_serve(args, get, sleep, now, _slot_kwargs)
    return _cmd_fetch(args, get, sleep, now, _slot_kwargs, _mutexes)
