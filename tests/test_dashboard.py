import tempfile
import unittest
from pathlib import Path

from rotracker.dashboard import build_dashboard, item_payload
from rotracker.db import RunRecord, connect, insert_trades, record_run
from rotracker.items import ItemNotFound, ack_gaps, add_item, remove_item
from rotracker.normalize import assign_trade_keys, normalize_trade
from tests.helpers import fixture_rows

NOW = "2026-12-13T12:00:00"


def load_items(conn, *item_ids):
    for item_id in item_ids:
        insert_trades(conn, assign_trade_keys([normalize_trade(r, item_id) for r in fixture_rows(item_id)]), NOW)
        add_item(conn, item_id, None, "2026-12-01T00:00:00")


def run(at, item_id, status="ok", gap="none", error=None):
    return RunRecord(at, item_id, status, 1000, 0, 0, gap, error)


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = connect(Path(self._tmp.name) / "market.db")

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def item(self, data, item_id):
        return next(i for i in data["items"] if i["item_id"] == item_id)

    def test_trades_and_problems_match_old_shape(self):
        load_items(self.conn, 25865, 470469)
        record_run(self.conn, run("2026-12-13T09:00:00", 25865, gap="possible_gap"))
        record_run(self.conn, run("2026-12-13T11:00:00", 25865))
        data = build_dashboard(self.conn, NOW)
        self.assertEqual(data["generated_at"], NOW)
        self.assertEqual([i["item_id"] for i in data["items"]], [25865, 470469])
        gem = self.item(data, 25865)
        self.assertEqual(gem["name"], "時間の宝石")
        self.assertEqual(len(gem["trades"]), 1000)
        dates = [t[0] for t in gem["trades"]]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(gem["trades"][-1], ["2026-12-13T10:48:17", 515000.0, 12, 0, 0, 0, 0, None, "none"])
        self.assertEqual(gem["last_status"], "ok")
        self.assertEqual(gem["last_success_at"], "2026-12-13T11:00:00")
        self.assertEqual([p["kind"] for p in gem["problems"]], ["possible_gap"])
        self.assertEqual(len(self.item(data, 470469)["trades"]), 1000)

    def test_trade_tuple_has_adjusted_price(self):
        load_items(self.conn, 470469)
        self.conn.execute("UPDATE trades SET card_status = 'ok', adjusted_unit_price = 800.0 WHERE card1 = 'トリスカード'")
        self.conn.commit()
        trades = self.item(build_dashboard(self.conn, NOW), 470469)["trades"]
        row = next(t for t in trades if t[8] == "ok")
        self.assertEqual((row[4], row[7]), (1, 800.0))

    def test_item_with_runs_but_no_trades(self):
        add_item(self.conn, 999, None, "2026-12-01T00:00:00")
        record_run(self.conn, run("2026-12-13T11:00:00", 999, status="error", error="boom"))
        item = self.item(build_dashboard(self.conn, NOW), 999)
        self.assertEqual(item["name"], "ID 999")
        self.assertEqual(item["trades"], [])
        self.assertIsNone(item["last_success_at"])
        self.assertEqual(item["last_status"], "error")
        self.assertEqual(item["problems"], [
            {"id": 1, "at": "2026-12-13T11:00:00", "kind": "error", "detail": "boom", "open": True}])

    def test_items_name_wins(self):
        load_items(self.conn, 25865)
        add_item(self.conn, 25865, "別名", NOW)
        self.assertEqual(item_payload(self.conn, 25865, NOW)["name"], "別名")

    def test_problems_window_7_days(self):
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        record_run(self.conn, run("2026-12-05T12:00:00", 1, status="error", error="old"))
        record_run(self.conn, run("2026-12-07T12:00:00", 1, status="error", error="recent"))
        problems = self.item(build_dashboard(self.conn, NOW), 1)["problems"]
        self.assertEqual([p["detail"] for p in problems], ["recent"])

    def open_flags(self, item_id=1):
        return [(p["kind"], p["open"]) for p in item_payload(self.conn, item_id, NOW)["problems"]]

    def test_failure_is_open_until_the_next_success(self):
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        record_run(self.conn, run("2026-12-13T08:00:00", 1))
        record_run(self.conn, run("2026-12-13T09:00:00", 1, status="error", error="503"))
        self.assertEqual(self.open_flags(), [("error", True)])
        record_run(self.conn, run("2026-12-13T10:00:00", 2))  # another item's success changes nothing
        self.assertEqual(self.open_flags(), [("error", True)])
        record_run(self.conn, run("2026-12-13T11:00:00", 1))
        self.assertEqual(self.open_flags(), [("error", False)])  # kept as history

    def test_failure_recorded_at_the_success_time_is_not_open(self):
        # run_job adds an error run when something raises after the trades were stored.
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        record_run(self.conn, run("2026-12-13T09:00:00", 1))
        record_run(self.conn, run("2026-12-13T09:00:00", 1, status="error", error="unexpected"))
        self.assertEqual(self.open_flags(), [("error", False)])

    def test_failure_of_a_paused_or_since_resumed_item_is_not_open(self):
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        record_run(self.conn, run("2026-12-13T09:00:00", 1, status="error", error="503"))
        for sql, expected in (("status = 'paused'", False),
                              ("status = 'active', resumed_at = '2026-12-13T10:00:00'", False),
                              ("resumed_at = '2026-12-13T08:00:00'", True)):
            with self.subTest(sql=sql):
                self.conn.execute(f"UPDATE items SET {sql} WHERE item_id = 1")
                self.conn.commit()
                self.assertEqual(self.open_flags(), [("error", expected)])

    def test_gap_is_open_until_acknowledged(self):
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        record_run(self.conn, run("2026-12-13T08:00:00", 1, gap="possible_gap"))
        record_run(self.conn, run("2026-12-13T09:00:00", 1, gap="ambiguous_boundary"))
        record_run(self.conn, run("2026-12-13T10:00:00", 1))
        self.assertEqual(self.open_flags(), [("ambiguous_boundary", True), ("possible_gap", True)])
        ack_gaps(self.conn, 1, 1)
        self.assertEqual(self.open_flags(), [("ambiguous_boundary", True), ("possible_gap", False)])
        ack_gaps(self.conn, 1, 2)
        self.assertEqual(self.open_flags(), [("ambiguous_boundary", False), ("possible_gap", False)])
        record_run(self.conn, run("2026-12-13T11:00:00", 1, gap="possible_gap"))
        self.assertEqual(self.open_flags()[0], ("possible_gap", True))

    def test_removed_items_excluded_and_order(self):
        add_item(self.conn, 30, None, "2026-12-01T00:00:00")
        add_item(self.conn, 10, None, "2026-12-02T00:00:00")
        add_item(self.conn, 20, None, "2026-12-03T00:00:00")
        remove_item(self.conn, 10, NOW)
        data = build_dashboard(self.conn, NOW)
        self.assertEqual([i["item_id"] for i in data["items"]], [30, 20])
        self.assertEqual(item_payload(self.conn, 10, NOW)["status"], "removed")
        with self.assertRaises(ItemNotFound):
            item_payload(self.conn, 12345, NOW)

    def test_job_last_run_fallback_ignores_screen_runs(self):
        conn = self.conn
        record_run(conn, RunRecord("2026-12-13T11:00:00", 1, "ok", 1, 1, 0, "none", None, "screen"))
        record_run(conn, RunRecord("2026-12-13T09:00:00", 1, "ok", 1, 1, 0, "none", None, "job"))
        d = build_dashboard(conn, NOW)
        self.assertEqual(d["job_last_run_at"], "2026-12-13T09:00:00")
        self.assertTrue(d["job_stale"])

    def test_job_runs_preferred(self):
        self.conn.execute("INSERT INTO job_runs (started_at) VALUES ('2026-12-13T11:30:00')")
        self.conn.commit()
        d = build_dashboard(self.conn, NOW)
        self.assertEqual(d["job_last_run_at"], "2026-12-13T11:30:00")
        self.assertFalse(d["job_stale"])

    def test_no_runs_at_all(self):
        d = build_dashboard(self.conn, NOW)
        self.assertIsNone(d["job_last_run_at"])
        self.assertFalse(d["job_stale"])
        self.assertEqual(d["items"], [])

    def test_overdue_and_alert_fields(self):
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        add_item(self.conn, 2, None, "2026-12-01T00:00:00")
        add_item(self.conn, 3, None, "2026-12-13T11:00:00")
        self.conn.execute("UPDATE items SET status='paused', paused_at=? WHERE item_id=2", ("2026-12-10T00:00:00",))
        self.conn.execute("UPDATE items SET last_success_at='2026-12-13T10:00:00', interval_hours=3, "
                          "last_attempt_at='2026-12-13T11:00:00', last_attempt_ok=0 WHERE item_id=3")
        self.conn.commit()
        d = build_dashboard(self.conn, NOW)
        i1, i2, i3 = (self.item(d, n) for n in (1, 2, 3))
        self.assertTrue(i1["overdue"] and i1["alert"])
        self.assertTrue(i2["overdue"])
        self.assertFalse(i2["alert"])
        self.assertEqual((i2["status"], i2["paused_at"]), ("paused", "2026-12-10T00:00:00"))
        self.assertFalse(i3["overdue"])
        self.assertTrue(i3["alert"])
        # resumed after the failed attempt: no alert
        self.conn.execute("UPDATE items SET resumed_at='2026-12-13T11:30:00' WHERE item_id=3")
        self.conn.commit()
        self.assertFalse(self.item(build_dashboard(self.conn, NOW), 3)["alert"])

    def test_manual_suppresses_stale_and_overdue(self):
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        add_item(self.conn, 3, None, "2026-12-13T11:00:00")
        self.conn.execute("UPDATE items SET last_success_at='2026-12-13T10:00:00', interval_hours=3, "
                          "last_attempt_at='2026-12-13T11:00:00', last_attempt_ok=0 WHERE item_id=3")
        self.conn.execute("INSERT INTO job_runs (started_at) VALUES ('2026-12-01T00:00:00')")
        self.conn.commit()
        self.assertTrue(build_dashboard(self.conn, NOW)["job_stale"])
        d = build_dashboard(self.conn, NOW, fetch_mode="manual")
        i1, i3 = self.item(d, 1), self.item(d, 3)
        self.assertFalse(d["job_stale"])
        self.assertFalse(i1["overdue"])
        self.assertFalse(i1["alert"])
        self.assertFalse(i3["overdue"])
        self.assertTrue(i3["alert"])  # a failed attempt still alerts
        self.assertFalse(item_payload(self.conn, 1, NOW, fetch_mode="manual")["overdue"])
        self.assertTrue(item_payload(self.conn, 1, NOW)["overdue"])

    def test_next_fetch(self):
        add_item(self.conn, 1, None, "2026-12-01T00:00:00")
        with self.conn:
            self.conn.execute("INSERT INTO job_runs (started_at) VALUES ('2026-12-13T11:21:07')")

        def next_fetch(due, attempt, status="active", mode="tray"):
            with self.conn:
                self.conn.execute("UPDATE items SET next_due_at = ?, last_attempt_at = ?, status = ?",
                                  (due, attempt, status))
            return item_payload(self.conn, 1, NOW, fetch_mode=mode)["next_fetch"]

        tried, due = "2026-12-13T11:00:00", "2026-12-13T14:00:00"
        for mode in ("tray", "scheduler", "manual", None):
            with self.subTest(mode=mode):
                self.assertEqual(next_fetch(due, tried, mode=mode), {"at": "2026-12-13T14:21:07"})
        self.assertEqual(next_fetch("2026-12-14T11:00:00", tried), {"at": "2026-12-13T17:21:07"})
        self.assertEqual(next_fetch(NOW, tried), {"at": "2026-12-13T12:21:07"})  # due: the next check
        self.assertEqual(next_fetch(None, None), {"at": "2026-12-13T12:21:07"})
        self.assertIsNone(next_fetch(due, tried, status="paused"))
        with self.conn:
            self.conn.execute("UPDATE job_runs SET started_at = '2026-12-13T10:30:00'")
        self.assertEqual(next_fetch(None, None), {"at": None})  # the check itself is late

    def test_schedule_hint_only_scheduler_or_dev(self):
        for t in ("2026-12-13T03:00:00", "2026-12-13T06:00:00", "2026-12-13T09:00:00"):
            self.conn.execute("INSERT INTO job_runs (started_at) VALUES (?)", (t,))
        self.conn.commit()
        for mode, expected in ((None, True), ("scheduler", True), ("tray", False), ("manual", False)):
            with self.subTest(mode=mode):
                self.assertEqual(build_dashboard(self.conn, NOW, fetch_mode=mode)["schedule_hint"], expected)

    def test_fetch_mode_in_payload(self):
        self.assertIsNone(build_dashboard(self.conn, NOW)["fetch_mode"])
        self.assertEqual(build_dashboard(self.conn, NOW, fetch_mode="tray")["fetch_mode"], "tray")

    def test_schedule_hint(self):
        for t in ("2026-12-13T03:00:00", "2026-12-13T06:00:00", "2026-12-13T09:00:00"):
            self.conn.execute("INSERT INTO job_runs (started_at) VALUES (?)", (t,))
        self.conn.commit()
        self.assertTrue(build_dashboard(self.conn, NOW)["schedule_hint"])
        self.conn.execute("INSERT INTO job_runs (started_at) VALUES ('2026-12-13T10:00:00')")
        self.conn.commit()
        self.assertFalse(build_dashboard(self.conn, NOW)["schedule_hint"])


if __name__ == "__main__":
    unittest.main()
