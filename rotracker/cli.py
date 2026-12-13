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
from rotracker.fetch import now_jst, run_job
from rotracker.items import import_config_if_empty
from rotracker.server import make_server

log = logging.getLogger("rotracker")


def setup_logging(log_dir: Path, today: str) -> None:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("rotracker")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    root.setLevel(logging.INFO)
    root.propagate = False
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.FileHandler(log_dir / f"{today}.log", encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    root.addHandler(sh)


def _today() -> str:
    return datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rotracker")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("fetch")
    s.add_argument("--config", type=Path, default=Path("config.yaml"))
    s.add_argument("--db", type=Path, default=Path("data/market.db"))
    s.add_argument("--log-dir", type=Path, default=Path("logs"))
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--db", type=Path, default=Path("data/market.db"))
    s.add_argument("--config", type=Path, default=Path("config.yaml"))
    s.add_argument("--log-dir", type=Path, default=Path("logs"))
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


def _cmd_fetch(args, get, sleep, now, slot_kwargs) -> int:
    run_start = now()  # one clock reading: import time and job start (card prices are valued as of it)
    conn = connect(args.db)
    try:
        if not _import_config(conn, args.config, run_start):
            return 2
        log.info("fetch start")
        result = run_job(conn, args.db, run_start, get=get, sleep=sleep, now=now, slot_kwargs=slot_kwargs)
    finally:
        conn.close()
    c = result.card_counts
    if c is not None:
        log.info(
            "cards: checked=%d searches=%d lookups=%d ok=%d not_found=%d no_trades=%d fetch_failed=%d invalid=%d",
            c["checked"], c["searches"], c["lookups"], c["ok"], c["not_found"], c["no_trades"],
            c["fetch_failed"], c["invalid"],
        )
    errors = sum(1 for r in result.runs if r.status != "ok")
    log.info("fetch done: %d ok, %d error, %d skipped, %d paused",
             len(result.runs) - errors, errors, len(result.skipped), len(result.paused))
    return 1 if errors else 0


def _cmd_serve(args, get, sleep, now, slot_kwargs) -> int:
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


def main(argv: list[str] | None = None, *, _get=None, _sleep=None, _now=None, _slot_kwargs=None) -> int:
    """Entry point. `_get` / `_sleep` / `_now` are test hooks replacing HTTP, waiting and the clock."""
    args = _parser().parse_args(argv)
    setup_logging(args.log_dir, _today())
    cmd = _cmd_serve if args.command == "serve" else _cmd_fetch
    return cmd(args, _get or http_get, _sleep or time.sleep, _now or now_jst, _slot_kwargs)
