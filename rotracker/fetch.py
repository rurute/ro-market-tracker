"""Fetch pipeline: API -> normalize -> gap check -> store -> run record."""
from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from rotracker.api import FetchError, fetch_trades, http_get
from rotracker.cards import price_pending_cards
from rotracker.db import (
    GAP_NONE, RunRecord, check_gap, insert_trades, latest_log_date, record_run,
)
from rotracker.items import due_items, pause_stale
from rotracker.normalize import BadTradeRow, assign_trade_keys, normalize_trade, parse_log_date

from rotracker.schedule import guard_allows
from rotracker.slot import RequestSlot, new_holder, run_with_slot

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


@dataclass
class JobResult:
    runs: list[RunRecord]
    skipped: list[int]
    paused: list[int]
    card_counts: dict | None


def _price_cards_gated(conn, db_path, run_start, job_id, get, sleep, slot_kwargs, job_wait) -> dict | None:
    """Price pending cards at most once per GUARD; every request goes through the request slot."""
    try:
        last = conn.execute(
            "SELECT started_at FROM job_runs WHERE card_priced = 1 AND id != ? "
            "ORDER BY started_at DESC LIMIT 1", (job_id,)).fetchone()
        if last is not None and not guard_allows(last["started_at"], run_start):
            return None
        holder = new_holder()

        def gate(fn, *args):
            return run_with_slot(RequestSlot(db_path, holder, **(slot_kwargs or {})), job_wait, fn, *args)

        counts = price_pending_cards(conn, run_start, get, sleep, gate=gate)
        with conn:
            conn.execute("UPDATE job_runs SET card_priced = 1 WHERE id = ?", (job_id,))
        return counts
    except Exception:
        # Card prices are best effort: they never change the fetch result.
        log.exception("card pricing failed")
        return None


def run_job(
    conn: sqlite3.Connection,
    db_path: Path,
    run_start: str,
    *,
    get: Getter,
    sleep: Sleeper,
    now: Callable[[], str],
    clock: Callable[[], float] = time.time,
    slot_kwargs: dict | None = None,
    job_wait: float = 300.0,
) -> JobResult:
    from rotracker.acquire import attempt_item  # acquire imports this module

    with conn:
        job_id = conn.execute("INSERT INTO job_runs (started_at) VALUES (?)", (run_start,)).lastrowid
    paused = pause_stale(conn, run_start)
    runs: list[RunRecord] = []
    skipped: list[int] = []
    for item_id in due_items(conn, run_start):
        try:
            outcome = attempt_item(
                conn, db_path, item_id, source="job", attempt_time=run_start, now=now,
                wait_max=job_wait, get=get, sleep=sleep, clock=clock, slot_kwargs=slot_kwargs)
        except Exception as e:  # never let one item stop the rest
            log.exception("item=%d unexpected error", item_id)
            run = RunRecord(run_start, item_id, "error", 0, 0, 0, GAP_NONE, f"unexpected: {e}", "job")
            try:
                record_run(conn, run)
            except Exception:
                log.exception("item=%d could not record run", item_id)
            runs.append(run)
            continue
        if outcome.fetched:
            run = outcome.run
            log.info(
                "item=%d status=%s received=%d inserted=%d skipped=%d gap=%s",
                run.item_id, run.status, run.received, run.inserted, run.skipped, run.gap,
            )
            runs.append(run)
        else:
            skipped.append(item_id)
            log.info("item=%d skipped (%s)", item_id, outcome.note)
    card_counts = _price_cards_gated(conn, db_path, run_start, job_id, get, sleep, slot_kwargs, job_wait)
    return JobResult(runs, skipped, paused, card_counts)
