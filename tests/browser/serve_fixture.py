"""Serve the dashboard against a temporary DB and a fake official site, for browser checks.

Run: python3 tests/browser/serve_fixture.py --port 8799 [--all-paused] [--delay SECONDS]
    [--mode tray|scheduler|manual [--fail-switch]]
"""
import argparse
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from rotracker.acquire import attempt_item  # noqa: E402
from rotracker.db import connect  # noqa: E402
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


class SlowGet(FixtureGet):
    """FixtureGet whose searches always hit, and whose trade fetches take `delay` seconds."""

    def __init__(self, delay):
        # Candidates from the search fixture that have no trade fixture get the card trades.
        super().__init__(overrides={1001837: FixtureGet.card_trades, 4348: FixtureGet.card_trades},
                         search_override=SEARCH_RESULT)
        self.delay = delay

    def __call__(self, url):
        if not url.startswith(SEARCH_PREFIX):
            time.sleep(self.delay)
        return super().__call__(url)


def seed(db_path, all_paused, overdue=False):
    get = FixtureGet()
    with connect(db_path) as conn:
        for item_id, name, at in SEEDS:
            if overdue and item_id == SEEDS[0][0]:
                at = "2026-12-11T00:00:00"  # long ago: overdue unless the mode is manual
            add_item(conn, item_id, name, at)
            attempt_item(conn, db_path, item_id, source="job", attempt_time=at, now=lambda at=at: at,
                         wait_max=5, get=get, sleep=lambda s: None, slot_kwargs={"gap": 0})
        with conn:
            conn.execute("INSERT INTO job_runs (started_at) VALUES (?)", ("2026-12-13T11:30:00",))
            paused = [s[0] for s in SEEDS] if all_paused else [TRIS_CARD_ID]
            conn.executemany("UPDATE items SET status='paused', paused_at=? WHERE item_id=?",
                             [(PAUSED_AT, i) for i in paused])


def fake_hooks(mode, fail_switch):
    """AppHooks that remember the settings in memory, for browser checks."""
    state = {"mode": mode, "autostart": False}

    def set_settings(new_mode, autostart):
        if fail_switch:
            return {"ok": False, "error": "設定を変えられませんでした: テスト", "warnings": []}
        state.update(mode=new_mode, autostart=autostart)
        return {"ok": True, "error": None, "warnings": []}

    return AppHooks(
        fetch_mode=lambda: state["mode"],
        get_settings=lambda: {**state, "data_dir": "C:\\fixture\\ROMarketTracker", "warnings": []},
        set_settings=set_settings,
        show=lambda: None,
        open_data_dir=lambda: print("open-data-dir requested", flush=True),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8799)
    p.add_argument("--all-paused", action="store_true")
    p.add_argument("--delay", type=float, default=2.0, help="seconds each fake trade fetch takes")
    p.add_argument("--overdue", action="store_true", help="make the first item overdue")
    p.add_argument("--mode", choices=["tray", "scheduler", "manual"], help="attach fake app hooks in this mode")
    p.add_argument("--fail-switch", action="store_true", help="with --mode: every settings change fails")
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "market.db"
        seed(db_path, args.all_paused, args.overdue)
        server = make_server(db_path, args.port, get=SlowGet(args.delay), now=lambda: NOW,
                             slot_kwargs={"gap": 0},
                             hooks=fake_hooks(args.mode, args.fail_switch) if args.mode else None)
        print(f"serving http://localhost:{args.port}/ (db {db_path})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
