import json
import tempfile
import unittest
from pathlib import Path

from rotracker.db import (
    GAP_AMBIGUOUS, GAP_NONE, GAP_POSSIBLE, RunRecord, check_gap, connect,
    insert_trades, latest_log_date, record_run,
)
from rotracker.normalize import assign_trade_keys, normalize_trade

FIXTURES = Path(__file__).parent / "fixtures"


def keyed_fixture(name, item_id):
    rows = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return assign_trade_keys([normalize_trade(r, item_id) for r in rows])


def count(conn):
    return conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]


class DbTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "sub" / "market.db"
        self.conn = connect(self.path)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_insert_twice_no_growth(self):
        keyed = keyed_fixture("item_25865.json", 25865)
        self.assertEqual(insert_trades(self.conn, keyed, "2026-12-13T12:00:00"), 1000)
        self.assertEqual(insert_trades(self.conn, keyed, "2026-12-13T15:00:00"), 0)
        self.assertEqual(count(self.conn), 1000)

    def test_latest_log_date(self):
        insert_trades(self.conn, keyed_fixture("item_25865.json", 25865), "2026-12-13T12:00:00")
        self.assertEqual(latest_log_date(self.conn, 25865), "2026-12-13T10:55:39")
        self.assertIsNone(latest_log_date(self.conn, 470469))

    def test_check_gap_four_cases(self):
        t10, t11, t12 = "2026-12-01T10:00:00", "2026-12-01T11:00:00", "2026-12-01T12:00:00"
        self.assertEqual(check_gap(1000, t12, t11), GAP_POSSIBLE)
        self.assertEqual(check_gap(1000, t11, t11), GAP_AMBIGUOUS)
        self.assertEqual(check_gap(1000, t10, t11), GAP_NONE)
        self.assertEqual(check_gap(1000, t12, None), GAP_NONE)
        self.assertEqual(check_gap(999, t12, t11), GAP_NONE)
        self.assertEqual(check_gap(1000, None, t11), GAP_POSSIBLE)

    def test_boundary_undercount_documented(self):
        t = keyed_fixture("item_25865.json", 25865)[0][1]
        insert_trades(self.conn, assign_trade_keys([t] * 3), "2026-12-13T12:00:00")
        insert_trades(self.conn, assign_trade_keys([t] * 4), "2026-12-13T15:00:00")
        self.assertEqual(count(self.conn), 4)

    def test_concurrent_connections_no_duplicates(self):
        keyed = keyed_fixture("item_25865.json", 25865)
        other = connect(self.path)
        try:
            insert_trades(self.conn, keyed, "2026-12-13T12:00:00")
            insert_trades(other, keyed, "2026-12-13T12:00:01")
        finally:
            other.close()
        self.assertEqual(count(self.conn), 1000)

    def test_record_run_roundtrip(self):
        run = RunRecord("2026-12-13T12:00:00", 25865, "error", 0, 0, 0, GAP_NONE, "boom")
        record_run(self.conn, run)
        rows = self.conn.execute("SELECT * FROM fetch_runs").fetchall()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(
            (r["run_started_at"], r["item_id"], r["status"], r["received"], r["inserted"],
             r["skipped"], r["gap"], r["error"]),
            ("2026-12-13T12:00:00", 25865, "error", 0, 0, 0, "none", "boom"),
        )

    def test_trade_columns_roundtrip(self):
        keyed = keyed_fixture("item_470469.json", 470469)
        insert_trades(self.conn, keyed, "2026-12-13T12:00:00")
        r = self.conn.execute(
            "SELECT * FROM trades WHERE card3 = ? AND refining_level = 7", ("極限の魔力",)
        ).fetchone()
        self.assertIsNotNone(r)
        self.assertEqual(r["first_seen_at"], "2026-12-13T12:00:00")
        self.assertEqual(r["item_id"], 470469)


if __name__ == "__main__":
    unittest.main()
