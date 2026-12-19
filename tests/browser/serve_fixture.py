"""Serve the dashboard against a temporary DB and a fake official site, for browser checks.

Run: python3 tests/browser/serve_fixture.py --port 8799 [--all-paused] [--many] [--problems] [--delay SECONDS]
    [--mode tray|scheduler|manual [--fail-switch] [--fail-open] [--update ready|ready-failed|notify|downloading|error|uptodate]]
"""
import argparse
import json
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from rotracker.acquire import attempt_item  # noqa: E402
from rotracker.db import RunRecord, connect, record_run  # noqa: E402
from rotracker.items import add_item  # noqa: E402
from rotracker.server import AppHooks, make_server  # noqa: E402
from tests.helpers import FIXTURES, SEARCH_PREFIX, TRIS_CARD_ID, FixtureGet  # noqa: E402

NOW = "2026-12-13T12:00:00"  # fixed clock: just after the newest fixture trade
SEEDS = [  # (item_id, name, fetched at)
    (25865, None, "2026-12-13T11:30:00"),
    (470469, None, "2026-12-13T11:30:00"),
    (TRIS_CARD_ID, "トリスカード", "2026-12-10T04:00:00"),
]
PAUSED_AT = "2026-12-10T05:00:00"
SEARCH_RESULT = (FIXTURES / "search_name_tris_card.json").read_bytes()
MANY_AT = "2026-12-13T11:30:00"


def many_items():
    """17 more items for --many: {item_id: (name, trades bytes)}, each with its own trend."""
    rows = json.loads((FIXTURES / "item_25865.json").read_text(encoding="utf-8"))
    newest = max(datetime.fromisoformat(r["log_date"][:19]) for r in rows)
    out = {}
    for k in range(1, 18):
        slope = ((k * 7) % 13 - 6) / 10  # -0.6 .. +0.6, rising and falling items mixed
        made = []
        for r in rows:
            days_ago = (newest - datetime.fromisoformat(r["log_date"][:19])).total_seconds() / 86400
            price = int(int(r["price"]) * (1 + k * 0.37) * (1 + slope * -days_ago / 30))
            made.append(dict(r, price=max(1, price)))
        out[900000 + k] = (f"ダミー{k:02d}", json.dumps(made).encode())
    return out


class SlowGet(FixtureGet):
    """FixtureGet whose searches always hit, and whose trade fetches take `delay` seconds."""

    def __init__(self, delay, extra=None):
        # Candidates from the search fixture that have no trade fixture get the card trades.
        super().__init__(overrides={1001837: FixtureGet.card_trades, 4348: FixtureGet.card_trades, **(extra or {})},
                         search_override=SEARCH_RESULT)
        self.delay = delay

    def __call__(self, url):
        if not url.startswith(SEARCH_PREFIX):
            time.sleep(self.delay)
        return super().__call__(url)


def seed(db_path, all_paused, overdue=False, many=None):
    get = FixtureGet(overrides={i: b for i, (_, b) in (many or {}).items()})
    seeds = SEEDS + [(i, name, MANY_AT) for i, (name, _) in (many or {}).items()]
    with connect(db_path) as conn:
        for item_id, name, at in seeds:
            if overdue and item_id == SEEDS[0][0]:
                at = "2026-12-11T00:00:00"  # long ago: overdue unless the mode is manual
            add_item(conn, item_id, name, at)
            attempt_item(conn, db_path, item_id, source="job", attempt_time=at, now=lambda at=at: at,
                         wait_max=5, get=get, sleep=lambda s: None, slot_kwargs={"gap": 0})
        with conn:
            conn.execute("INSERT INTO job_runs (started_at) VALUES (?)", ("2026-12-13T11:30:00",))
            paused = [s[0] for s in seeds] if all_paused else [TRIS_CARD_ID]
            conn.executemany("UPDATE items SET status='paused', paused_at=? WHERE item_id=?",
                             [(PAUSED_AT, i) for i in paused])


def seed_problems(db_path):
    with closing(connect(db_path)) as conn:
        for item_id, gap in ((SEEDS[0][0], "possible_gap"), (SEEDS[1][0], "none")):
            record_run(conn, RunRecord("2026-12-13T11:40:00", item_id, "error", 0, 0, 0, "none", "HTTP Error 503"))
            record_run(conn, RunRecord("2026-12-13T11:45:00", item_id, "ok", 1000, 9, 0, gap, None))


def fake_hooks(mode, fail_switch, update=None, fail_open=False):
    """AppHooks that remember the settings in memory, for browser checks."""
    state = {"mode": mode, "autostart": False}

    def set_settings(new_mode, autostart):
        if fail_switch:
            return {"ok": False, "error": "設定を変えられませんでした: テスト", "warnings": []}
        state.update(mode=new_mode, autostart=autostart)
        return {"ok": True, "error": None, "warnings": []}

    def open_about(url):
        print(f"open-about requested: {url}", flush=True)
        return not fail_open

    return AppHooks(
        fetch_mode=lambda: state["mode"],
        get_settings=lambda: {**state, "data_dir": "C:\\fixture\\ROMarketTracker", "warnings": []},
        set_settings=set_settings,
        show=lambda: None,
        open_data_dir=lambda: print("open-data-dir requested", flush=True),
        open_about=open_about,
        **(fake_update(update) if update else {}),
    )


def fake_update(kind):
    """update_* hooks for a fixed state, for browser checks."""
    base = {"available": True, "current": "0.1.0", "latest": "0.2.0", "percent": 0,
            "release_url": "https://example.invalid/r", "message": None}
    states = {
        "ready": {"status": "ready"},
        "ready-failed": {"status": "ready", "message": "v0.2.0 に更新できませんでした。ログ: C:\\logs\\setup-0.2.0.log"},
        "notify": {"status": "notify"},
        "downloading": {"status": "downloading", "percent": 42},
        "error": {"status": "error", "message": "確認できませんでした: timed out"},
        "uptodate": {"status": "idle", "message": "最新です"},
    }
    status = {**base, **states[kind]}
    return dict(
        update_status=lambda: dict(status),
        update_check=lambda: print("update-check requested", flush=True),
        update_install=lambda: {"ok": False, "message": "取得の途中です。終わってから押してください"},
        open_url=lambda url: print(f"open-url requested: {url}", flush=True) or True,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8799)
    p.add_argument("--all-paused", action="store_true")
    p.add_argument("--delay", type=float, default=2.0, help="seconds each fake trade fetch takes")
    p.add_argument("--overdue", action="store_true", help="make the first item overdue")
    p.add_argument("--problems", action="store_true",
                   help="first item: a resolved failure and a possible gap; second: a resolved failure only")
    p.add_argument("--many", action="store_true", help="add 17 dummy items (20 in all)")
    p.add_argument("--mode", choices=["tray", "scheduler", "manual"], help="attach fake app hooks in this mode")
    p.add_argument("--fail-switch", action="store_true", help="with --mode: every settings change fails")
    p.add_argument("--fail-open", action="store_true", help="with --mode: the links in the settings panel fail")
    p.add_argument("--update", choices=["ready", "ready-failed", "notify", "downloading", "error", "uptodate"],
                   help="with --mode: fake update state")
    args = p.parse_args()
    if args.update and not args.mode:
        p.error("--update requires --mode")
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "market.db"
        many = many_items() if args.many else None
        seed(db_path, args.all_paused, args.overdue, many)
        if args.problems:
            seed_problems(db_path)
        extra = {i: b for i, (_, b) in (many or {}).items()}
        server = make_server(db_path, args.port, get=SlowGet(args.delay, extra), now=lambda: NOW,
                             slot_kwargs={"gap": 0},
                             hooks=fake_hooks(args.mode, args.fail_switch, args.update, args.fail_open) if args.mode else None)
        print(f"serving http://localhost:{args.port}/ (db {db_path})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
