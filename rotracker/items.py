"""Tracked item list and its state transitions. Times are naive JST ISO strings."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from rotracker.config import load_config
from rotracker.schedule import add_hours, is_due, should_pause


class ItemNotFound(Exception):
    pass


class ItemRemoved(Exception):
    pass


def get_item(conn: sqlite3.Connection, item_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM items WHERE item_id = ?", (item_id,)).fetchone()


def import_config_if_empty(conn: sqlite3.Connection, config_path: Path, now: str) -> int:
    if conn.execute("SELECT 1 FROM items LIMIT 1").fetchone() is not None:
        return 0
    if not Path(config_path).exists():
        return 0
    configs = load_config(config_path)  # ConfigError propagates
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Re-check under the write lock: another process may have imported meanwhile.
        if conn.execute("SELECT 1 FROM items LIMIT 1").fetchone() is not None:
            conn.rollback()
            return 0
        for i, cfg in enumerate(configs):
            last = conn.execute(
                "SELECT run_started_at, status FROM fetch_runs WHERE item_id = ? "
                "ORDER BY run_started_at DESC LIMIT 1", (cfg.id,)).fetchone()
            ok = conn.execute(
                "SELECT run_started_at FROM fetch_runs WHERE item_id = ? AND status = 'ok' "
                "ORDER BY run_started_at DESC LIMIT 1", (cfg.id,)).fetchone()
            conn.execute(
                "INSERT INTO items (item_id, name, status, added_at, last_viewed_at, "
                "last_attempt_at, last_attempt_ok, last_success_at, interval_hours, next_due_at) "
                "VALUES (?, NULL, 'active', ?, ?, ?, ?, ?, 3, ?)",
                (cfg.id, add_hours(now, i / 3600), now,
                 last["run_started_at"] if last else None,
                 (1 if last["status"] == "ok" else 0) if last else None,
                 ok["run_started_at"] if ok else None,
                 now))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return len(configs)


def add_item(conn: sqlite3.Connection, item_id: int, name: str | None, now: str) -> str:
    # The existence check and the insert share one write transaction, so two
    # simultaneous first adds of the same item cannot both try to insert.
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = get_item(conn, item_id)
        if row is None:
            conn.execute(
                "INSERT INTO items (item_id, name, status, added_at, last_viewed_at) "
                "VALUES (?, ?, 'active', ?, ?)", (item_id, name, now, now))
            conn.commit()
            return "new"
        prev = row["status"]
        if prev == "removed":
            conn.execute(
                "UPDATE items SET status='active', added_at=?, resumed_at=?, removed_at=NULL "
                "WHERE item_id=?", (now, now, item_id))
        elif prev == "paused":
            conn.execute(
                "UPDATE items SET status='active', resumed_at=?, paused_at=NULL "
                "WHERE item_id=?", (now, item_id))
        conn.execute("UPDATE items SET last_viewed_at=? WHERE item_id=?", (now, item_id))
        if name is not None:
            conn.execute("UPDATE items SET name=? WHERE item_id=?", (name, item_id))
        conn.commit()
        return prev
    except BaseException:
        conn.rollback()
        raise


def open_item(conn: sqlite3.Connection, item_id: int, now: str) -> str:
    row = get_item(conn, item_id)
    if row is None:
        raise ItemNotFound(item_id)
    prev = row["status"]
    if prev == "removed":
        raise ItemRemoved(item_id)
    with conn:
        if prev == "paused":
            conn.execute(
                "UPDATE items SET status='active', resumed_at=?, paused_at=NULL "
                "WHERE item_id=?", (now, item_id))
        conn.execute("UPDATE items SET last_viewed_at=? WHERE item_id=?", (now, item_id))
    return prev


def remove_item(conn: sqlite3.Connection, item_id: int, now: str) -> None:
    row = get_item(conn, item_id)
    if row is None:
        raise ItemNotFound(item_id)
    if row["status"] == "removed":
        return
    with conn:
        conn.execute("UPDATE items SET status='removed', removed_at=? WHERE item_id=?",
                     (now, item_id))


def ack_gaps(conn: sqlite3.Connection, item_id: int, run_id: int) -> None:
    """The person has seen this item's gap warnings up to fetch_runs.id `run_id`.

    Never moves back, and never past the item's newest run: that would hide warnings still to come.
    """
    if get_item(conn, item_id) is None:
        raise ItemNotFound(item_id)
    with conn:
        conn.execute(
            "UPDATE items SET gap_ack_run_id = MAX(COALESCE(gap_ack_run_id, 0), "
            "MIN(?, (SELECT COALESCE(MAX(id), 0) FROM fetch_runs WHERE item_id = items.item_id))) "
            "WHERE item_id = ?", (run_id, item_id))


def pause_stale(conn: sqlite3.Connection, now: str) -> list[int]:
    rows = conn.execute(
        "SELECT item_id, last_viewed_at FROM items WHERE status='active' "
        "ORDER BY added_at, item_id").fetchall()
    ids = [r["item_id"] for r in rows if should_pause(r["last_viewed_at"], now)]
    with conn:
        for item_id in ids:
            conn.execute("UPDATE items SET status='paused', paused_at=? WHERE item_id=?",
                         (now, item_id))
    return ids


def list_items(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM items WHERE status IN ('active','paused') "
        "ORDER BY added_at, item_id").fetchall()


def due_items(conn: sqlite3.Connection, run_start: str) -> list[int]:
    rows = conn.execute(
        "SELECT item_id, next_due_at, last_attempt_at FROM items WHERE status='active' "
        "ORDER BY added_at, item_id").fetchall()
    return [r["item_id"] for r in rows if is_due(r["next_due_at"], run_start, r["last_attempt_at"])]
