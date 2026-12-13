import inspect
import io
import time
from contextlib import redirect_stderr
import tempfile
import unittest
import urllib.error
from pathlib import Path

from rotracker.db import connect
from rotracker.fetch import run_job
from rotracker.items import add_item
from rotracker.slot import RequestSlot
from tests.helpers import FixtureGet, close_rotracker_logging, fixture_rows, seed_trade

ITEMS = [25865, 470469]
T0 = "2026-12-13T12:00:00"
SLOT = {"gap": 0, "poll": 0.001}


class FetchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db_path = self.tmp / "market.db"
        self.conn = connect(self.db_path)
        self.sleeps = []

    def tearDown(self):
        self.conn.close()
        close_rotracker_logging()
        self._tmp.cleanup()

    def run_items(self, items, get, run_start=T0, **kw):
        for i in items:
            if self.conn.execute("SELECT 1 FROM items WHERE item_id = ?", (i,)).fetchone() is None:
                add_item(self.conn, i, None, run_start)
        kw.setdefault("slot_kwargs", SLOT)
        return run_job(self.conn, self.db_path, run_start, get=get, sleep=self.sleeps.append,
                       now=lambda: run_start, **kw).runs

    def runs_in_db(self):
        return self.conn.execute("SELECT * FROM fetch_runs ORDER BY id").fetchall()

    def test_two_items_ok(self):
        runs = self.run_items(ITEMS, FixtureGet())
        self.assertEqual([r.status for r in runs], ["ok", "ok"])
        self.assertEqual([r.inserted for r in runs], [1000, 1000])
        self.assertEqual(len(self.runs_in_db()), 2)

    def test_second_run_inserts_nothing(self):
        self.run_items(ITEMS[:1], FixtureGet())
        runs = self.run_items(ITEMS[:1], FixtureGet(), run_start="2026-12-13T16:00:00")
        self.assertEqual(runs[0].inserted, 0)
        self.assertEqual(runs[0].gap, "none")

    def test_possible_gap_recorded(self):
        seed_trade(self.conn, 25865, "2026-11-01 00:00:00.000")
        runs = self.run_items(ITEMS[:1], FixtureGet())
        self.assertEqual(runs[0].gap, "possible_gap")
        self.assertEqual(self.runs_in_db()[0]["gap"], "possible_gap")

    def test_gap_uses_raw_oldest_even_if_row_bad(self):
        rows = fixture_rows(25865)
        self.assertEqual(rows[-1]["log_date"], "2026-11-28 22:17:31.000")
        rows[-1] = dict(rows[-1], price="abc")
        seed_trade(self.conn, 25865, "2026-11-28 22:17:31.000")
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

    def cli_args(self, items="25865, 470469", db="cli.db"):
        cfg = self.tmp / "config.yaml"
        cfg.write_text("items:\n" + "".join(f"  - id: {i}\n" for i in items.split(", ")), encoding="utf-8")
        return ["fetch", "--config", str(cfg), "--db", str(self.tmp / db), "--log-dir", str(self.tmp / "logs")]

    def cli(self, args, get, **kw):
        from rotracker.cli import main

        kw.setdefault("_now", lambda: T0)
        return main(args, _get=get, _sleep=lambda s: None, _slot_kwargs=SLOT, **kw)

    def set_due(self, item_id, due):
        self.conn.execute("UPDATE items SET next_due_at = ? WHERE item_id = ?", (due, item_id))
        self.conn.commit()

    def test_only_due_items_fetched_with_15_min_slack(self):
        for i in ITEMS:
            add_item(self.conn, i, None, T0)
        self.set_due(25865, "2026-12-13T12:15:00")
        self.set_due(470469, "2026-12-13T12:16:00")
        runs = self.run_items(ITEMS, FixtureGet())
        self.assertEqual([r.item_id for r in runs], [25865])

    def test_skipped_items_do_not_change_exit_code(self):
        self.cli(self.cli_args(), FixtureGet())
        c = connect(self.tmp / "cli.db")
        c.execute("UPDATE items SET next_due_at = NULL, last_attempt_at = NULL")
        c.execute("UPDATE items SET fetching_holder = 'other', fetching_until = ? WHERE item_id = 25865",
                  (time.time() + 600,))
        c.commit()
        c.close()
        get = FixtureGet()
        self.assertEqual(self.cli(self.cli_args(), get, _now=lambda: "2026-12-13T13:00:00"), 0)
        self.assertEqual([x for x in get.calls if isinstance(x, int)], [470469])

    def test_slot_wait_timeout_skips_item(self):
        add_item(self.conn, 25865, None, T0)
        holder = RequestSlot(self.db_path, "other", **SLOT)
        self.assertTrue(holder.acquire(1))
        try:
            result = run_job(self.conn, self.db_path, T0, get=FixtureGet(), sleep=lambda s: None,
                             now=lambda: T0, slot_kwargs=SLOT, job_wait=0.1)
        finally:
            holder.release(sent=False)
        self.assertEqual((result.runs, result.skipped), ([], [25865]))
        self.assertIsNone(self.conn.execute(
            "SELECT last_attempt_at FROM items WHERE item_id = 25865").fetchone()[0])

    def test_default_job_wait_is_300(self):
        self.assertEqual(inspect.signature(run_job).parameters["job_wait"].default, 300)

    def test_unexpected_error_recorded_and_others_continue(self):
        c = self.cli(self.cli_args(), FixtureGet({25865: RuntimeError("boom")}))
        self.assertEqual(c, 1)
        db = connect(self.tmp / "cli.db")
        rows = {r["item_id"]: r for r in db.execute("SELECT * FROM fetch_runs")}
        db.close()
        self.assertEqual(rows[25865]["status"], "error")
        self.assertIn("unexpected: boom", rows[25865]["error"])
        self.assertEqual(rows[470469]["status"], "ok")

    def test_attempt_item_exception_recorded_and_next_item_runs(self):
        from unittest import mock

        real = __import__("rotracker.acquire", fromlist=["attempt_item"]).attempt_item

        def flaky(conn, db_path, item_id, **kw):
            if item_id == 25865:
                raise RuntimeError("db broke")
            return real(conn, db_path, item_id, **kw)

        with mock.patch("rotracker.acquire.attempt_item", flaky):
            runs = self.run_items(ITEMS, FixtureGet())
        self.assertEqual([(r.item_id, r.status) for r in runs], [(25865, "error"), (470469, "ok")])
        self.assertEqual(runs[0].error, "unexpected: db broke")
        self.assertEqual(runs[0].source, "job")
        self.assertEqual(len(self.runs_in_db()), 2)

    def test_run_started_at_is_job_start_for_all_items(self):
        self.run_items(ITEMS, FixtureGet())
        self.assertEqual({r["run_started_at"] for r in self.runs_in_db()}, {T0})
        self.assertEqual({r["source"] for r in self.runs_in_db()}, {"job"})

    def test_pause_before_fetch(self):
        add_item(self.conn, 25865, None, T0)
        self.conn.execute("UPDATE items SET last_viewed_at = '2026-10-01T00:00:00'")
        self.conn.commit()
        get = FixtureGet()
        result = run_job(self.conn, self.db_path, T0, get=get, sleep=lambda s: None,
                         now=lambda: T0, slot_kwargs=SLOT)
        self.assertEqual((result.runs, result.paused), ([], [25865]))
        self.assertEqual(get.calls, [])

    def test_job_runs_recorded_even_when_nothing_due(self):
        self.run_items([], FixtureGet())
        rows = self.conn.execute("SELECT started_at, card_priced FROM job_runs").fetchall()
        self.assertEqual([tuple(r) for r in rows], [(T0, 1)])

    def test_cards_priced_at_most_every_2h45m(self):
        def priced():
            return [r[0] for r in self.conn.execute(
                "SELECT started_at FROM job_runs WHERE card_priced = 1 ORDER BY started_at")]

        self.run_items([470469], FixtureGet(), run_start="2026-12-13T12:00:00")
        self.assertEqual(priced(), ["2026-12-13T12:00:00"])
        self.run_items([470469], FixtureGet(), run_start="2026-12-13T13:00:00")
        self.assertEqual(priced(), ["2026-12-13T12:00:00"])
        self.run_items([470469], FixtureGet(), run_start="2026-12-13T14:45:00")
        self.assertEqual(priced(), ["2026-12-13T12:00:00", "2026-12-13T14:45:00"])

    def test_card_requests_go_through_slot(self):
        slot_used = []
        real_acquire = RequestSlot.acquire

        def spy(slot, wait_max):
            slot_used.append(wait_max)
            return real_acquire(slot, wait_max)

        from unittest import mock

        with mock.patch.object(RequestSlot, "acquire", spy):
            self.run_items([470469], FixtureGet())
        # 1 item attempt, then the card search and lookup (and the second card's search)
        self.assertGreaterEqual(len(slot_used), 4)

    def test_busy_slot_makes_card_requests_fetch_failed(self):
        self.run_items([470469], FixtureGet(), job_wait=0.05)  # item fetched, cards priced normally
        self.conn.execute("UPDATE trades SET card_status = 'pending'")
        self.conn.execute("DELETE FROM card_items")
        self.conn.execute("DELETE FROM job_runs")
        self.conn.commit()
        holder = RequestSlot(self.db_path, "other", **SLOT)
        self.assertTrue(holder.acquire(1))
        try:
            self.run_items([], FixtureGet(), job_wait=0.05)
        finally:
            holder.release(sent=False)
        statuses = {r[0] for r in self.conn.execute("SELECT card_status FROM trades WHERE has_card = 1")}
        self.assertEqual(statuses, {"fetch_failed"})

    def test_busy_slot_stops_pricing_further_cards(self):
        from unittest import mock

        self.run_items([470469], FixtureGet(), job_wait=0.05)
        self.conn.execute("UPDATE trades SET card_status = 'pending'")
        self.conn.execute("DELETE FROM card_items")
        self.conn.execute("DELETE FROM job_runs")
        self.conn.commit()
        n_cards = self.conn.execute(
            "SELECT COUNT(DISTINCT card1) FROM trades WHERE has_card = 1").fetchone()[0]
        self.assertGreaterEqual(n_cards, 1)
        holder = RequestSlot(self.db_path, "other", **SLOT)
        self.assertTrue(holder.acquire(1))
        real_acquire = RequestSlot.acquire
        tries = []

        def spy(slot, wait_max):
            tries.append(wait_max)
            return real_acquire(slot, wait_max)

        try:
            with mock.patch.object(RequestSlot, "acquire", spy):
                get = FixtureGet()
                self.run_items([], get, job_wait=0.05)
        finally:
            holder.release(sent=False)
        self.assertEqual(len(tries), 1)  # one busy answer, then no more tries
        self.assertEqual(get.calls, [])

    def card_rows(self):
        c = connect(self.tmp / "cli.db")
        try:
            return {r["card1"]: (r["card_status"], r["card_value"]) for r in c.execute(
                "SELECT card1, card_status, card_value FROM trades WHERE has_card = 1")}
        finally:
            c.close()

    def test_cli_import_and_exit_codes(self):
        bad_cfg = self.tmp / "bad.yaml"
        bad_cfg.write_text("items: []\n", encoding="utf-8")
        args = ["fetch", "--config", str(bad_cfg), "--db", str(self.tmp / "e.db"), "--log-dir", str(self.tmp / "logs")]
        self.assertEqual(self.cli(args, FixtureGet()), 2)
        self.assertEqual(self.cli(self.cli_args(), FixtureGet()), 0)
        c = connect(self.tmp / "cli.db")
        self.assertEqual(c.execute("SELECT COUNT(*) FROM items").fetchone()[0], 2)
        c.execute("UPDATE items SET next_due_at = NULL, last_attempt_at = NULL")
        c.commit()
        c.close()
        self.assertEqual(self.cli(self.cli_args(), FixtureGet({470469: b"<html>"}), _now=lambda: "2026-12-13T13:00:00"), 1)

    def test_cli_has_no_report_command(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.cli(["report"], FixtureGet())

    def test_cli_fetch_prices_cards(self):
        self.assertEqual(self.cli(self.cli_args("470469"), FixtureGet()), 0)
        self.assertEqual(self.card_rows(), {"トリスカード": ("ok", 1000000.0),
                                            "[LoVA] 真化キマカード": ("not_found", None)})

    def test_cli_card_lookup_failure_does_not_change_exit(self):
        get = FixtureGet(search_override=b"<html>")
        self.assertEqual(self.cli(self.cli_args("470469"), get, _now=lambda: T0), 0)
        self.assertEqual({v[0] for v in self.card_rows().values()}, {"fetch_failed"})

    def test_cli_card_price_uses_fetch_start_time(self):
        times = iter([T0])
        now = lambda: next(times, "2026-12-21T12:00:00")
        base = FixtureGet.card_trades[0]
        get = FixtureGet()
        get.card_trades = [dict(base, price=100, log_date="2026-12-07 00:00:00.000"),
                           dict(base, price=1000, log_date="2026-11-01 00:00:00.000")]
        self.assertEqual(self.cli(self.cli_args("470469"), get, _now=now), 0)
        self.assertEqual(self.card_rows()["トリスカード"], ("ok", 100.0))

    def test_cli_logs_card_counts(self):
        self.cli(self.cli_args("470469"), FixtureGet())
        logs = "".join(p.read_text(encoding="utf-8") for p in (self.tmp / "logs").glob("*.log"))
        line = next(l for l in logs.splitlines() if "cards: checked=" in l)
        self.assertIn("lookups=", line)


if __name__ == "__main__":
    unittest.main()
