"""SQLite storage, run records and the gap check."""
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from rotracker.normalize import Trade, slot_flags

FULL_RESPONSE_SIZE = 1000
GAP_NONE = "none"
GAP_POSSIBLE = "possible_gap"
GAP_AMBIGUOUS = "ambiguous_boundary"
CARD_STATUS_RETRY = ("pending", "fetch_failed")

_CARD_COLUMNS = {
    "has_card": "INTEGER NOT NULL DEFAULT 0",
    "has_enchant": "INTEGER NOT NULL DEFAULT 0",
    "card_value": "REAL",
    "adjusted_unit_price": "REAL",
    "card_status": "TEXT NOT NULL DEFAULT 'none'",
}
_TRADE_COLUMNS = [f.name for f in fields(Trade)]


def _column_sql() -> str:
    cols = []
    for f in fields(Trade):
        if f.name in _CARD_COLUMNS:
            continue
        t = f.type if isinstance(f.type, str) else f.type.__name__
        base = t.split("|")[0].strip()
        sql = {"int": "INTEGER", "float": "REAL", "str": "TEXT"}[base]
        not_null = "" if "None" in t else " NOT NULL"
        cols.append(f"{f.name} {sql}{not_null}")
    cols += [f"{name} {sql}" for name, sql in _CARD_COLUMNS.items()]
    return ",\n  ".join(cols)


_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY,
  trade_key TEXT NOT NULL UNIQUE,
  first_seen_at TEXT NOT NULL,
  {_column_sql()}
);
CREATE INDEX IF NOT EXISTS trades_item_date ON trades (item_id, log_date);
CREATE TABLE IF NOT EXISTS fetch_runs (
  id INTEGER PRIMARY KEY,
  run_started_at TEXT NOT NULL,
  item_id INTEGER NOT NULL,
  status TEXT NOT NULL,
  received INTEGER NOT NULL,
  inserted INTEGER NOT NULL,
  skipped INTEGER NOT NULL,
  gap TEXT NOT NULL,
  error TEXT,
  source TEXT NOT NULL DEFAULT 'job'
);
CREATE INDEX IF NOT EXISTS fetch_runs_item ON fetch_runs (item_id, run_started_at);
CREATE TABLE IF NOT EXISTS card_items (
  name TEXT PRIMARY KEY,
  item_id INTEGER,
  looked_up_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
  item_id INTEGER PRIMARY KEY, name TEXT, status TEXT NOT NULL,
  added_at TEXT NOT NULL, last_viewed_at TEXT, paused_at TEXT, removed_at TEXT, resumed_at TEXT,
  last_attempt_at TEXT, last_attempt_ok INTEGER, last_success_at TEXT, interval_hours REAL,
  next_due_at TEXT, fetching_until REAL, fetching_holder TEXT, rate_per_hour REAL, gap_ack_run_id INTEGER);
CREATE TABLE IF NOT EXISTS search_cache (query TEXT PRIMARY KEY, results TEXT NOT NULL, searched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS job_runs (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, card_priced INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS request_slot (id INTEGER PRIMARY KEY CHECK (id = 1), holder TEXT, expires_at REAL, next_allowed_at REAL);
INSERT OR IGNORE INTO request_slot (id, holder, expires_at, next_allowed_at) VALUES (1, NULL, NULL, 0);
"""


@dataclass
class RunRecord:
    run_started_at: str
    item_id: int
    status: str
    received: int
    inserted: int
    skipped: int
    gap: str
    error: str | None
    source: str = "job"  # "job" or "screen"


def connect(path: Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_SCHEMA)
        _add_column(conn, "fetch_runs", "source", "TEXT NOT NULL DEFAULT 'job'")
        _add_column(conn, "items", "gap_ack_run_id", "INTEGER")
        _migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _add_column(conn: sqlite3.Connection, table: str, column: str, sql_type: str) -> None:
    def present() -> bool:
        return any(r[1] == column for r in conn.execute(f"PRAGMA table_info({table})"))

    if present():
        return
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")
        conn.commit()
    except sqlite3.OperationalError:
        if not present():  # not a duplicate-column race with another process
            raise


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {r[1] for r in conn.execute("PRAGMA table_info(trades)")}
    missing = [c for c in _CARD_COLUMNS if c not in existing]
    if not missing:
        return
    # One explicit transaction: sqlite3 would otherwise commit each ALTER on its own, and an
    # interrupted backfill would leave the columns present but the old rows never classified.
    conn.execute("BEGIN IMMEDIATE")
    try:
        existing = {r[1] for r in conn.execute("PRAGMA table_info(trades)")}
        missing = [c for c in _CARD_COLUMNS if c not in existing]
        if not missing:  # another process migrated while we waited for the lock
            conn.rollback()
            return
        for name in missing:
            conn.execute(f"ALTER TABLE trades ADD COLUMN {name} {_CARD_COLUMNS[name]}")
        rows = conn.execute("SELECT id, card1, card2, card3, card4 FROM trades").fetchall()
        updates = []
        for r in rows:
            has_card, has_enchant = slot_flags([r[1], r[2], r[3], r[4]])
            updates.append((has_card, has_enchant, "pending" if has_card else "none", r[0]))
        conn.executemany(
            "UPDATE trades SET has_card = ?, has_enchant = ?, card_status = ? WHERE id = ?", updates
        )
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def insert_trades(conn: sqlite3.Connection, keyed: list[tuple[str, Trade]], first_seen_at: str) -> int:
    cols = ["trade_key", "first_seen_at", *_TRADE_COLUMNS, "card_status"]
    sql = f"INSERT OR IGNORE INTO trades ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    before = conn.total_changes
    with conn:
        conn.executemany(
            sql,
            (
                [key, first_seen_at, *(getattr(t, c) for c in _TRADE_COLUMNS),
                 "pending" if t.has_card else "none"]
                for key, t in keyed
            ),
        )
    return conn.total_changes - before


def latest_log_date(conn: sqlite3.Connection, item_id: int) -> str | None:
    row = conn.execute("SELECT MAX(log_date) FROM trades WHERE item_id = ?", (item_id,)).fetchone()
    return row[0]


def record_run(conn: sqlite3.Connection, run: RunRecord) -> None:
    d = asdict(run)
    with conn:
        conn.execute(
            f"INSERT INTO fetch_runs ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})",
            list(d.values()),
        )


def check_gap(received: int, oldest_log_date: str | None, stored_latest: str | None) -> str:
    if received != FULL_RESPONSE_SIZE or stored_latest is None:
        return GAP_NONE
    if oldest_log_date is None or oldest_log_date > stored_latest:
        return GAP_POSSIBLE
    if oldest_log_date == stored_latest:
        return GAP_AMBIGUOUS
    return GAP_NONE
