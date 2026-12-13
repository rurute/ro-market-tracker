"""Fetch pipeline: API -> normalize -> gap check -> store -> run record."""
from __future__ import annotations

import logging
import sqlite3
import time
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from rotracker.api import FetchError, fetch_trades, http_get
from rotracker.config import ItemConfig
from rotracker.db import (
    GAP_NONE, RunRecord, check_gap, insert_trades, latest_log_date, record_run,
)
from rotracker.normalize import BadTradeRow, assign_trade_keys, normalize_trade, parse_log_date

log = logging.getLogger("rotracker.fetch")

Getter = Callable[[str], bytes]
Sleeper = Callable[[float], None]


def now_jst() -> str:
    return datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%dT%H:%M:%S")


def fetch_and_store(
    conn: sqlite3.Connection, item_id: int, run_started_at: str, source: str,
    get: Getter, sleep: Sleeper,
) -> RunRecord:
    try:
        raw = fetch_trades(item_id, get=get, sleep=sleep)
    except FetchError as e:
        run = RunRecord(run_started_at, item_id, "error", 0, 0, 0, GAP_NONE, str(e), source)
        record_run(conn, run)
        log.error("item=%d fetch failed: %s", item_id, e)
        return run

    trades = []
    skipped = 0
    for i, row in enumerate(raw):
        try:
            trades.append(normalize_trade(row, item_id))
        except BadTradeRow as e:
            skipped += 1
            log.warning("item=%d skipped row %d: %s", item_id, i, e)

    # The boundary comes from every row's timestamp, including rows that failed to normalize.
    dates = [d for d in (parse_log_date(r.get("log_date")) if isinstance(r, dict) else None for r in raw) if d]
    oldest = min(dates) if dates else None
    gap = check_gap(len(raw), oldest, latest_log_date(conn, item_id))

    inserted = insert_trades(conn, assign_trade_keys(trades), run_started_at)
    run = RunRecord(run_started_at, item_id, "ok", len(raw), inserted, skipped, gap, None, source)
    record_run(conn, run)
    if gap != GAP_NONE:
        log.warning("item=%d gap=%s (oldest in response %s)", item_id, gap, oldest)
    return run


def run_fetch(
    conn: sqlite3.Connection,
    items: list[ItemConfig],
    get: Getter = http_get,
    sleep: Sleeper = time.sleep,
    interval: float = 2.0,
    now: Callable[[], str] = now_jst,
) -> list[RunRecord]:
    runs: list[RunRecord] = []
    for i, item in enumerate(items):
        if i > 0:
            sleep(interval)
        started = now()
        try:
            run = fetch_and_store(conn, item.id, started, "job", get, sleep)
        except Exception as e:  # never let one item stop the rest
            log.exception("item=%d unexpected error", item.id)
            run = RunRecord(started, item.id, "error", 0, 0, 0, GAP_NONE, f"unexpected: {e}")
            try:
                record_run(conn, run)
            except Exception:
                log.exception("item=%d could not record run", item.id)
        log.info(
            "item=%d status=%s received=%d inserted=%d skipped=%d gap=%s",
            run.item_id, run.status, run.received, run.inserted, run.skipped, run.gap,
        )
        runs.append(run)
    return runs
