"""Build the single-file HTML report from the database."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ASSETS = Path(__file__).parent / "report_assets"
CHART_JS_URL = "https://cdn.jsdelivr.net/npm/chart.js@4"
PROBLEM_WINDOW_DAYS = 7


def _items(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute(
        "SELECT item_id FROM trades UNION SELECT item_id FROM fetch_runs ORDER BY item_id"
    ).fetchall()
    return [r[0] for r in rows]


def _item_data(conn: sqlite3.Connection, item_id: int, since: str) -> dict:
    name_row = conn.execute(
        "SELECT item_name FROM trades WHERE item_id = ? AND item_name IS NOT NULL "
        "ORDER BY log_date DESC, id DESC LIMIT 1",
        (item_id,),
    ).fetchone()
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
    problems = []
    for r in conn.execute(
        "SELECT run_started_at, status, gap, error, received FROM fetch_runs "
        "WHERE item_id = ? AND run_started_at >= ? AND (status != 'ok' OR gap != 'none') "
        "ORDER BY run_started_at DESC, id DESC",
        (item_id, since),
    ):
        if r["status"] != "ok":
            problems.append({"at": r["run_started_at"], "kind": "error", "detail": r["error"] or ""})
        else:
            problems.append({"at": r["run_started_at"], "kind": r["gap"], "detail": f"received {r['received']}"})
    return {
        "item_id": item_id,
        "name": name_row[0] if name_row else f"ID {item_id}",
        "trades": trades,
        "last_success_at": last_success,
        "last_status": last[0] if last else None,
        "problems": problems,
    }


def build_report_data(conn: sqlite3.Connection, generated_at: str, item_ids: list[int] | None = None) -> dict:
    """item_ids: the configured items, in config order; None shows every item in the DB."""
    since = (datetime.fromisoformat(generated_at) - timedelta(days=PROBLEM_WINDOW_DAYS)).strftime(
        "%Y-%m-%dT%H:%M:%S"
    )
    return {
        "generated_at": generated_at,
        "items": [_item_data(conn, item_id, since) for item_id in (item_ids if item_ids is not None else _items(conn))],
    }


def render_report(data: dict) -> str:
    # Escape <, > and & so no API string can change how the HTML tokenizer reads the script block.
    payload = (
        json.dumps(data, ensure_ascii=False)
        .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    )
    css = (ASSETS / "report.css").read_text(encoding="utf-8")
    agg = (ASSETS / "aggregate.js").read_text(encoding="utf-8")
    app = (ASSETS / "report.js").read_text(encoding="utf-8")
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<title>RO 相場トラッカー</title>
<style>
{css}
</style>
<script src="{CHART_JS_URL}"></script>
</head>
<body>
<header id="top"></header>
<section id="status-detail"></section>
<main id="tiles"></main>
<section id="detail"></section>
<script id="data" type="application/json">{payload}</script>
<script>
{agg}
</script>
<script>
{app}
</script>
</body>
</html>
"""


def write_report(
    conn: sqlite3.Connection, out_path: Path, generated_at: str, item_ids: list[int] | None = None
) -> None:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    html = render_report(build_report_data(conn, generated_at, item_ids))
    fd, tmp = tempfile.mkstemp(dir=out_path.parent, prefix=".report-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(html)
        os.replace(tmp, out_path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
