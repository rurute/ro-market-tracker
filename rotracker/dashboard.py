"""Dashboard data: per-item trades and problems plus job and item status."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from rotracker.items import ItemNotFound, get_item, list_items
from rotracker.schedule import due_at, item_alert, item_overdue, job_stale, next_check_at, three_hour_schedule_suspected

PROBLEM_WINDOW_DAYS = 7


def item_payload(conn: sqlite3.Connection, item_id: int, now: str, fetch_mode: str | None = None) -> dict:
    row = get_item(conn, item_id)
    if row is None:
        raise ItemNotFound(item_id)
    since = (datetime.fromisoformat(now) - timedelta(days=PROBLEM_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    name = row["name"]
    if not name:
        name_row = conn.execute(
            "SELECT item_name FROM trades WHERE item_id = ? AND item_name IS NOT NULL "
            "ORDER BY log_date DESC, id DESC LIMIT 1",
            (item_id,),
        ).fetchone()
        name = name_row[0] if name_row else f"ID {item_id}"
    trades = [
        list(r)
        for r in conn.execute(
            "SELECT log_date, unit_price, item_count, refining_level, has_card, has_enchant, grade_level, "
            "adjusted_unit_price, card_status "
            "FROM trades WHERE item_id = ? ORDER BY log_date, id",
            (item_id,),
        )
    ]
    last_success = conn.execute(
        "SELECT MAX(run_started_at) FROM fetch_runs WHERE item_id = ? AND status = 'ok'", (item_id,)
    ).fetchone()[0]
    last = conn.execute(
        "SELECT status FROM fetch_runs WHERE item_id = ? ORDER BY run_started_at DESC, id DESC LIMIT 1",
        (item_id,),
    ).fetchone()
    # "open" problems are the ones still worth a warning: a failure until the next success (and, as in
    # item_alert, only while the item is tracked), a gap until the person acknowledges it (a later
    # success does not bring the lost trades back).
    def failure_open(at: str) -> bool:
        return (row["status"] == "active" and (last_success is None or at > last_success)
                and (row["resumed_at"] is None or at >= row["resumed_at"]))

    problems = []
    for r in conn.execute(
        "SELECT id, run_started_at, status, gap, error, received FROM fetch_runs "
        "WHERE item_id = ? AND run_started_at >= ? AND (status != 'ok' OR gap != 'none') "
        "ORDER BY run_started_at DESC, id DESC",
        (item_id, since),
    ):
        if r["status"] != "ok":
            problems.append({"id": r["id"], "at": r["run_started_at"], "kind": "error",
                             "detail": r["error"] or "", "open": failure_open(r["run_started_at"])})
        else:
            problems.append({"id": r["id"], "at": r["run_started_at"], "kind": r["gap"],
                             "detail": f"received {r['received']}",
                             "open": r["id"] > (row["gap_ack_run_id"] or 0)})
    overdue = (fetch_mode != "manual" and item_overdue(
        row["last_success_at"], row["interval_hours"], row["added_at"], row["resumed_at"], now))
    # When the hourly check will fetch it. {"at": None}: that check is late, so any moment now. Decided
    # here and not on the page, whose own generated_at is older than the reply to an open or an add.
    next_fetch = None
    if row["status"] == "active":
        due = due_at(row["next_due_at"], row["last_attempt_at"])
        next_fetch = {"at": next_check_at(due, _job_last_run_at(conn), now)}
    alert = item_alert(
        row["status"], row["last_attempt_ok"], row["last_attempt_at"], row["resumed_at"], overdue)
    return {
        "item_id": item_id,
        "name": name,
        "trades": trades,
        "last_success_at": last_success,
        "last_status": last[0] if last else None,
        "problems": problems,
        "status": row["status"],
        "paused_at": row["paused_at"],
        "overdue": overdue,
        "alert": alert,
        "next_fetch": next_fetch,
    }


def _job_last_run_at(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT started_at FROM job_runs ORDER BY started_at DESC, id DESC LIMIT 1").fetchone()
    if row:
        return row[0]
    return conn.execute("SELECT MAX(run_started_at) FROM fetch_runs WHERE source = 'job'").fetchone()[0]


def build_dashboard(conn: sqlite3.Connection, now: str, fetch_mode: str | None = None) -> dict:
    job_last = _job_last_run_at(conn)
    starts = [r[0] for r in conn.execute(
        "SELECT started_at FROM job_runs ORDER BY started_at DESC, id DESC LIMIT 3")]
    return {
        "generated_at": now,
        "job_last_run_at": job_last,
        "fetch_mode": fetch_mode,
        "job_stale": fetch_mode != "manual" and job_stale(job_last, now),
        "schedule_hint": fetch_mode in (None, "scheduler") and three_hour_schedule_suspected(starts),
        "items": [item_payload(conn, r["item_id"], now, fetch_mode) for r in list_items(conn)],
    }
