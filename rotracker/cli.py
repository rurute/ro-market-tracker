from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from rotracker.config import ConfigError, load_config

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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    setup_logging(args.log_dir, _today())
    if args.command == "fetch":
        try:
            items = load_config(args.config)
        except ConfigError as e:
            print(f"config error: {e}", file=sys.stderr)
            return 2
        log.info("loaded %d items from %s", len(items), args.config)
        return 0
    return 0
