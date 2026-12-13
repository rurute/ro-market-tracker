"""SQLite storage, run records and the gap check."""
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from rotracker.normalize import Trade

FULL_RESPONSE_SIZE = 1000
GAP_NONE = "none"
GAP_POSSIBLE = "possible_gap"
GAP_AMBIGUOUS = "ambiguous_boundary"

_TRADE_COLUMNS = [f.name for f in fields(Trade)]


def _column_sql() -> str:
    cols = []
    for f in fields(Trade):
        t = f.type if isinstance(f.type, str) else f.type.__name__
        base = t.split("|")[0].strip()
        sql = {"int": "INTEGER", "float": "REAL", "str": "TEXT"}[base]
        not_null = "" if "None" in t else " NOT NULL"
        cols.append(f"{f.name} {sql}{not_null}")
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
  error TEXT
);
CREATE INDEX IF NOT EXISTS fetch_runs_item ON fetch_runs (item_id, run_started_at);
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


def connect(path: Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA)
    return conn


def insert_trades(conn: sqlite3.Connection, keyed: list[tuple[str, Trade]], first_seen_at: str) -> int:
    cols = ["trade_key", "first_seen_at", *_TRADE_COLUMNS]
    sql = f"INSERT OR IGNORE INTO trades ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    before = conn.total_changes
    with conn:
        conn.executemany(
            sql,
            ([key, first_seen_at, *(getattr(t, c) for c in _TRADE_COLUMNS)] for key, t in keyed),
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
