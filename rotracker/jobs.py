from __future__ import annotations

import logging
from pathlib import Path

from rotracker.db import connect
from rotracker.fetch import run_job

log = logging.getLogger("rotracker")


def run_job_logged(db_path: Path, *, get, sleep, now, run_start: str | None = None, slot_kwargs=None) -> int:
    """One fetch job with the standard log lines. Returns the exit code (0 ok, 1 if any item failed).

    `run_start` defaults to one reading of `now()`; the CLI passes the value it already used for the config import.
    """
    if run_start is None:
        run_start = now()
    conn = connect(db_path)
    try:
        log.info("fetch start")
        result = run_job(conn, db_path, run_start, get=get, sleep=sleep, now=now, slot_kwargs=slot_kwargs)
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
