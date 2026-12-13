import json
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path

from rotracker.config import ItemConfig
from rotracker.db import connect, insert_trades
from rotracker.fetch import run_fetch
from rotracker.normalize import assign_trade_keys, normalize_trade

FIXTURES = Path(__file__).parent / "fixtures"
ITEMS = [ItemConfig(25865), ItemConfig(470469)]
SEARCH_PREFIX = "https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name="
SEARCH_FIXTURE = (FIXTURES / "search_name_tris_card.json").read_bytes()
TRIS_CARD_ID = 300585


def fixture_rows(item_id):
    return json.loads((FIXTURES / f"item_{item_id}.json").read_text(encoding="utf-8"))


class FixtureGet:
    """Fake HTTP: returns the fixture for the item_id in the URL, or an override."""

    card_trades = [dict(json.loads((FIXTURES / "item_25865.json").read_text(encoding="utf-8"))[0],
                        price=1000000, item_count="1", log_date="2026-12-12 10:00:00.000")]

    def __init__(self, overrides=None, search_override=None):
        self.overrides = overrides or {}
        self.search_override = search_override
        self.calls = []

    def __call__(self, url):
        if url.startswith(SEARCH_PREFIX):
            self.calls.append(url)
            if self.search_override is not None:
                return self.search_override
            name = urllib.parse.unquote(url[len(SEARCH_PREFIX):])
            return SEARCH_FIXTURE if name == "トリスカード" else b'"none"'
        item_id = int(url.split("item_id=")[1].split("&")[0])
        self.calls.append(item_id)
        o = self.overrides.get(item_id)
        if isinstance(o, Exception):
            raise o
        if o is not None:
            return o if isinstance(o, bytes) else json.dumps(o).encode()
        if item_id == TRIS_CARD_ID:
            return json.dumps(self.card_trades).encode()
        return (FIXTURES / f"item_{item_id}.json").read_bytes()


def seed_trade(conn, item_id, log_date):
    raw = dict(fixture_rows(item_id)[0], log_date=log_date)
    insert_trades(conn, assign_trade_keys([normalize_trade(raw, item_id)]), "2026-11-01T00:00:00")


class FetchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.conn = connect(self.tmp / "market.db")
        self.sleeps = []

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def run_items(self, items, get):
        return run_fetch(self.conn, items, get=get, sleep=self.sleeps.append,
                         now=lambda: "2026-12-13T12:00:00")

    def runs_in_db(self):
        return self.conn.execute("SELECT * FROM fetch_runs ORDER BY id").fetchall()

    def test_two_items_ok(self):
        runs = self.run_items(ITEMS, FixtureGet())
        self.assertEqual([r.status for r in runs], ["ok", "ok"])
        self.assertEqual([r.inserted for r in runs], [1000, 1000])
        self.assertEqual(self.sleeps.count(2.0), 1)
        self.assertEqual(len(self.runs_in_db()), 2)

    def test_second_run_inserts_nothing(self):
        self.run_items(ITEMS[:1], FixtureGet())
        runs = self.run_items(ITEMS[:1], FixtureGet())
        self.assertEqual(runs[0].inserted, 0)
        self.assertEqual(runs[0].gap, "none")

    def test_possible_gap_recorded(self):
        seed_trade(self.conn, 25865, "2026-11-01 00:00:00.000")
        runs = self.run_items(ITEMS[:1], FixtureGet())
        self.assertEqual(runs[0].gap, "possible_gap")
        self.assertEqual(self.runs_in_db()[0]["gap"], "possible_gap")

    def test_gap_uses_raw_oldest_even_if_row_bad(self):
        rows = fixture_rows(25865)
        self.assertEqual(rows[-1]["log_date"], "2026-11-29 01:13:43.000")
        rows[-1] = dict(rows[-1], price="abc")
        seed_trade(self.conn, 25865, "2026-11-29 01:13:43.000")
        runs = self.run_items(ITEMS[:1], FixtureGet({25865: rows}))
        self.assertEqual(runs[0].gap, "ambiguous_boundary")
        self.assertEqual(runs[0].skipped, 1)

    def test_bad_row_skipped(self):
        rows = fixture_rows(25865)
        del rows[10]["log_date"]
        runs = self.run_items(ITEMS[:1], FixtureGet({25865: rows}))
        self.assertEqual((runs[0].status, runs[0].skipped, runs[0].inserted), ("ok", 1, 999))
        self.assertEqual(runs[0].received, 1000)

    def test_network_down_all_items(self):
        down = urllib.error.URLError("network down")
        runs = self.run_items(ITEMS, FixtureGet({25865: down, 470469: down}))
        self.assertEqual([r.status for r in runs], ["error", "error"])
        self.assertTrue(all("network down" in r.error for r in runs))
        self.assertEqual([r["status"] for r in self.runs_in_db()], ["error", "error"])

    def test_html_for_one_item_others_continue(self):
        runs = self.run_items(ITEMS, FixtureGet({25865: b"<!DOCTYPE html><html></html>"}))
        self.assertEqual([r.status for r in runs], ["error", "ok"])

    def test_cli_exit_codes(self):
        from rotracker.cli import main

        cfg = self.tmp / "config.yaml"
        cfg.write_text("items:\n  - id: 25865\n  - id: 470469\n", encoding="utf-8")
        args = ["fetch", "--config", str(cfg), "--db", str(self.tmp / "cli.db"),
                "--out", str(self.tmp / "out" / "report.html"), "--log-dir", str(self.tmp / "logs")]
        self.assertEqual(main(args, _get=FixtureGet(), _sleep=lambda s: None), 0)
        bad = FixtureGet({470469: b"<html>"})
        self.assertEqual(main(args, _get=bad, _sleep=lambda s: None), 1)


    def cli_args(self, items="25865, 470469"):
        cfg = self.tmp / "config.yaml"
        cfg.write_text("items:\n" + "".join(f"  - id: {i}\n" for i in items.split(", ")), encoding="utf-8")
        return ["fetch", "--config", str(cfg), "--db", str(self.tmp / "cli.db"),
                "--out", str(self.tmp / "out" / "report.html"), "--log-dir", str(self.tmp / "logs")]

    def card_rows(self):
        c = connect(self.tmp / "cli.db")
        try:
            return {r["card1"]: (r["card_status"], r["card_value"]) for r in c.execute(
                "SELECT card1, card_status, card_value FROM trades WHERE has_card = 1")}
        finally:
            c.close()

    def test_cli_fetch_prices_cards(self):
        from rotracker.cli import main

        self.assertEqual(main(self.cli_args("470469"), _get=FixtureGet(), _sleep=lambda s: None,
                              _now=lambda: "2026-12-13T12:00:00"), 0)
        self.assertEqual(self.card_rows(), {"トリスカード": ("ok", 1000000.0),
                                            "[LoVA] 真化キマカード": ("not_found", None)})

    def test_cli_card_lookup_failure_does_not_change_exit(self):
        from rotracker.cli import main

        get = FixtureGet(search_override=b"<html>")
        self.assertEqual(main(self.cli_args("470469"), _get=get, _sleep=lambda s: None), 0)
        self.assertEqual({v[0] for v in self.card_rows().values()}, {"fetch_failed"})

    def test_cli_card_price_uses_fetch_start_time(self):
        from rotracker.cli import main

        times = iter(["2026-12-13T12:00:00"])
        now = lambda: next(times, "2026-12-21T12:00:00")
        base = FixtureGet.card_trades[0]
        get = FixtureGet()
        get.card_trades = [dict(base, price=100, log_date="2026-12-07 00:00:00.000"),
                           dict(base, price=1000, log_date="2026-11-01 00:00:00.000")]
        self.assertEqual(main(self.cli_args("470469"), _get=get, _sleep=lambda s: None, _now=now), 0)
        self.assertEqual(self.card_rows()["トリスカード"], ("ok", 100.0))

    def test_cli_logs_card_counts(self):
        from rotracker.cli import main

        main(self.cli_args("470469"), _get=FixtureGet(), _sleep=lambda s: None)
        logs = "".join(p.read_text(encoding="utf-8") for p in (self.tmp / "logs").glob("*.log"))
        line = next(l for l in logs.splitlines() if "cards: checked=" in l)
        self.assertIn("lookups=", line)


if __name__ == "__main__":
    unittest.main()
