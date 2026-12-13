"""Fetch one item: guard -> request slot -> per-item lock -> request -> store -> update items.

The single path shared by the hourly job and the screen. Times are naive JST ISO strings.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from rotracker.db import GAP_NONE, RunRecord, record_run
from rotracker.fetch import Getter, Sleeper, fetch_and_store
from rotracker.items import ItemNotFound, get_item
from rotracker.schedule import MIN_INTERVAL_H, add_hours, guard_allows, next_interval_hours
from rotracker.slot import RequestSlot, new_holder

log = logging.getLogger(__name__)


@dataclass
class AttemptOutcome:
    fetched: bool
    run: RunRecord | None
    note: str | None  # None, "busy", "crowded" or "recent"


def _since(last_success_at: str | None, resumed_at: str | None) -> str | None:
    if resumed_at is None:
        return last_success_at
    if last_success_at is None or datetime.fromisoformat(resumed_at) > datetime.fromisoformat(last_success_at):
        return resumed_at
    return last_success_at


def _rate(inserted: int, since: str | None, at: str) -> float | None:
    if since is None:
        return None
    hours = (datetime.fromisoformat(at) - datetime.fromisoformat(since)).total_seconds() / 3600
    return inserted / hours if hours > 0 else None


def _claim(conn: sqlite3.Connection, item_id: int, holder: str, until: float, at: str,
           clock: Callable[[], float], source: str) -> str | None:
    """Re-read the item under a write lock and mark it as ours; return a note if we must not fetch."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT status, last_attempt_at, fetching_holder, fetching_until FROM items WHERE item_id = ?",
            (item_id,)).fetchone()
        if row is None:
            raise ItemNotFound(item_id)
        if source == "job" and row["status"] != "active":
            note = "inactive"  # removed or paused after due_items listed it
        elif row["fetching_holder"] is not None and (row["fetching_until"] or 0) > clock():
            note = "busy"
        elif not guard_allows(row["last_attempt_at"], at):
            note = "recent"
        else:
            note = None
            conn.execute(
                "UPDATE items SET fetching_holder = ?, fetching_until = ?, last_attempt_at = ? "
                "WHERE item_id = ?", (holder, until, at, item_id))
        conn.commit()
        return note
    except BaseException:
        conn.rollback()
        raise


def _store_result(conn: sqlite3.Connection, item_id: int, run: RunRecord, at: str) -> None:
    row = get_item(conn, item_id)
    with conn:
        if run.status == "ok":
            since = _since(row["last_success_at"], row["resumed_at"])
            interval = next_interval_hours(run.inserted, since, at, run.gap)
            conn.execute(
                "UPDATE items SET last_attempt_ok = 1, last_success_at = ?, interval_hours = ?, "
                "next_due_at = ?, rate_per_hour = ?, fetching_holder = NULL, fetching_until = NULL "
                "WHERE item_id = ?",
                (at, interval, add_hours(at, interval), _rate(run.inserted, since, at), item_id))
        else:
            conn.execute(
                "UPDATE items SET last_attempt_ok = 0, next_due_at = ?, "
                "fetching_holder = NULL, fetching_until = NULL WHERE item_id = ?",
                (add_hours(at, MIN_INTERVAL_H), item_id))


def _store_unexpected(conn: sqlite3.Connection, item_id: int, run: RunRecord | None, at: str,
                      source: str, e: Exception) -> RunRecord:
    if conn.in_transaction:
        conn.rollback()
    if run is None:  # fetch_and_store raised, so nothing was recorded yet
        run = RunRecord(at, item_id, "error", 0, 0, 0, GAP_NONE, f"unexpected: {e}", source)
        record_run(conn, run)
    with conn:
        conn.execute(
            "UPDATE items SET last_attempt_ok = ?, next_due_at = ?, "
            "fetching_holder = NULL, fetching_until = NULL WHERE item_id = ?",
            (1 if run.status == "ok" else 0, add_hours(at, MIN_INTERVAL_H), item_id))
    return run


def attempt_item(
    conn: sqlite3.Connection,
    db_path: Path,
    item_id: int,
    *,
    source: str,
    attempt_time: str | None,
    now: Callable[[], str],
    wait_max: float,
    get: Getter,
    sleep: Sleeper,
    clock: Callable[[], float] = time.time,
    slot_kwargs: dict | None = None,
) -> AttemptOutcome:
    if source == "screen":
        row = get_item(conn, item_id)
        if row is None:
            raise ItemNotFound(item_id)
        if not guard_allows(row["last_attempt_at"], now()):
            return AttemptOutcome(False, None, "recent")

    holder = new_holder()
    slot = RequestSlot(db_path, holder, **(slot_kwargs or {}))
    if not slot.acquire(wait_max):
        return AttemptOutcome(False, None, "crowded")

    sent = False
    try:
        at = attempt_time if attempt_time is not None else now()
        note = _claim(conn, item_id, holder, slot.expires_at(), at, clock, source)
        if note is not None:
            return AttemptOutcome(False, None, note)
        sent = True
        run = None
        try:
            run = fetch_and_store(conn, item_id, at, source, get, sleep)
            _store_result(conn, item_id, run, at)
        except Exception as e:
            log.exception("item=%d unexpected error during %s attempt", item_id, source)
            try:
                run = _store_unexpected(conn, item_id, run, at, source, e)
            except Exception:
                log.exception("item=%d could not record unexpected error", item_id)
                if run is None:
                    run = RunRecord(at, item_id, "error", 0, 0, 0, GAP_NONE,
                                    f"unexpected: {e}", source)
        return AttemptOutcome(True, run, None)
    finally:
        slot.release(sent=sent)
