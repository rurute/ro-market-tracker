from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from rotracker.api import http_get
from rotracker.config import ConfigError, load_config
from rotracker.db import connect
from rotracker.fetch import now_jst, run_fetch
from rotracker.report import write_report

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
    for name in ("fetch", "report"):
        s = sub.add_parser(name)
        s.add_argument("--config", type=Path, default=Path("config.yaml"))
        s.add_argument("--db", type=Path, default=Path("data/market.db"))
        s.add_argument("--out", type=Path, default=Path("out/report.html"))
        s.add_argument("--log-dir", type=Path, default=Path("logs"))
    return p


def _cmd_fetch(args, get, sleep) -> int:
    try:
        items = load_config(args.config)
    except ConfigError as e:
        # Logged (not only printed) so a broken config is visible when run by the scheduler.
        log.error("config error: %s", e)
        if not log.handlers:
            print(f"config error: {e}", file=sys.stderr)
        return 2
    log.info("fetch start: %d items", len(items))
    conn = connect(args.db)
    try:
        runs = run_fetch(conn, items, get=get, sleep=sleep)
        # Future: notification checks go here, using `runs` (spec「将来の通知」).
        _write_report(conn, args.out)
    finally:
        conn.close()
    errors = sum(1 for r in runs if r.status != "ok")
    log.info("fetch done: %d ok, %d error", len(runs) - errors, errors)
    return 1 if errors else 0


def _write_report(conn, out: Path) -> bool:
    try:
        write_report(conn, out, now_jst())
    except Exception:
        log.exception("report failed: %s", out)
        return False
    log.info("report written: %s", out)
    return True


def _cmd_report(args) -> int:
    conn = connect(args.db)
    try:
        return 0 if _write_report(conn, args.out) else 1
    finally:
        conn.close()


def main(argv: list[str] | None = None, *, _get=None, _sleep=None) -> int:
    """Entry point. `_get` / `_sleep` are test hooks replacing HTTP and waiting."""
    args = _parser().parse_args(argv)
    setup_logging(args.log_dir, _today())
    if args.command == "fetch":
        return _cmd_fetch(args, _get or http_get, _sleep or time.sleep)
    return _cmd_report(args)
