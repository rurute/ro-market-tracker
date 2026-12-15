import json
from contextlib import closing
import sqlite3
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
        self.assertEqual(latest_log_date(self.conn, 25865), "2026-12-13T10:48:17")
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


OLD_SCHEMA = """
CREATE TABLE trades (
  id INTEGER PRIMARY KEY, trade_key TEXT NOT NULL UNIQUE, first_seen_at TEXT NOT NULL,
  item_id INTEGER NOT NULL, item_name TEXT, world_id INTEGER NOT NULL, world TEXT,
  log_date TEXT NOT NULL, price_total INTEGER NOT NULL, item_count INTEGER NOT NULL,
  unit_price REAL NOT NULL, refining_level INTEGER NOT NULL, grade_level INTEGER NOT NULL,
  card_flag INTEGER NOT NULL, card1 TEXT, card2 TEXT, card3 TEXT, card4 TEXT,
  rand_option1 TEXT, rand_option2 TEXT, rand_option3 TEXT, rand_option4 TEXT, rand_option5 TEXT,
  attribute_stone TEXT, star_piece TEXT, mapname TEXT, make_flag INTEGER NOT NULL
);
CREATE INDEX trades_item_date ON trades (item_id, log_date);
CREATE TABLE fetch_runs (
  id INTEGER PRIMARY KEY, run_started_at TEXT NOT NULL, item_id INTEGER NOT NULL,
  status TEXT NOT NULL, received INTEGER NOT NULL, inserted INTEGER NOT NULL,
  skipped INTEGER NOT NULL, gap TEXT NOT NULL, error TEXT
);
"""


def _old_row(key, card1=None, card3=None):
    return (key, "2026-12-13T12:00:00", 470469, "x", 15, "Noatun", "2026-12-10T10:00:00",
            1000, 1, 1000.0, 7, 0, 1, card1, None, card3, None,
            None, None, None, None, None, None, None, "m", 0)


class NewTablesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "m.db"

    def tearDown(self):
        self._tmp.cleanup()

    def test_new_tables_and_slot_row(self):
        conn = connect(self.path)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"items", "search_cache", "job_runs", "request_slot"} <= names)
        rows = [tuple(r) for r in conn.execute("SELECT id, holder, next_allowed_at FROM request_slot")]
        self.assertEqual(rows, [(1, None, 0)])
        conn.close()

    def test_fetch_runs_source_added_to_old_db(self):
        old = sqlite3.connect(self.path)
        old.execute(
            "CREATE TABLE fetch_runs (id INTEGER PRIMARY KEY, run_started_at TEXT NOT NULL, "
            "item_id INTEGER NOT NULL, status TEXT NOT NULL, received INTEGER NOT NULL, "
            "inserted INTEGER NOT NULL, skipped INTEGER NOT NULL, gap TEXT NOT NULL, error TEXT)"
        )
        old.execute("INSERT INTO fetch_runs VALUES (1, '2026-12-13T12:00:00', 1, 'ok', 1, 1, 0, 'none', NULL)")
        old.commit()
        old.close()
        conn = connect(self.path)
        self.assertEqual(conn.execute("SELECT source FROM fetch_runs").fetchone()[0], "job")
        conn.close()

    def test_gap_ack_run_id_added_to_old_db(self):
        conn = connect(self.path)
        conn.execute("INSERT INTO items (item_id, status, added_at) VALUES (1, 'active', '2026-12-13T12:00:00')")
        conn.execute("ALTER TABLE items DROP COLUMN gap_ack_run_id")  # as the versions before it made the table
        conn.commit()
        conn.close()
        for _ in range(2):
            conn = connect(self.path)
            self.assertEqual([tuple(r) for r in conn.execute("SELECT item_id, gap_ack_run_id FROM items")], [(1, None)])
            conn.close()

    def test_record_run_writes_source(self):
        conn = connect(self.path)
        record_run(conn, RunRecord("2026-12-13T12:00:00", 1, "ok", 1, 1, 0, "none", None, "screen"))
        self.assertEqual(conn.execute("SELECT source FROM fetch_runs").fetchone()[0], "screen")
        conn.close()

    def test_connect_twice_keeps_one_slot_row(self):
        connect(self.path).close()
        conn = connect(self.path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM request_slot").fetchone()[0], 1)
        conn.close()


class CardColumnsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "market.db"

    def tearDown(self):
        self._tmp.cleanup()

    def test_new_columns_and_pending(self):
        conn = connect(self.path)
        insert_trades(conn, keyed_fixture("item_470469.json", 470469), "2026-12-13T12:00:00")
        q = lambda sql: conn.execute(sql).fetchone()[0]
        self.assertEqual(q("SELECT COUNT(*) FROM trades WHERE has_card = 1"), 2)
        self.assertEqual(q("SELECT COUNT(*) FROM trades WHERE has_card = 1 AND card_status = 'pending'"), 2)
        self.assertEqual(q("SELECT COUNT(*) FROM trades WHERE has_enchant = 1"), 63)
        self.assertEqual(q("SELECT COUNT(*) FROM trades WHERE has_card = 0 AND card_status = 'none'"),
                         q("SELECT COUNT(*) FROM trades") - 2)
        self.assertIsNotNone(conn.execute("SELECT * FROM card_items").fetchall())
        conn.close()

    def _make_old_db(self):
        import sqlite3
        c = sqlite3.connect(self.path)
        c.executescript(OLD_SCHEMA)
        c.executemany(f"INSERT INTO trades (trade_key, first_seen_at, item_id, item_name, world_id, world,"
                      f" log_date, price_total, item_count, unit_price, refining_level, grade_level, card_flag,"
                      f" card1, card2, card3, card4, rand_option1, rand_option2, rand_option3, rand_option4,"
                      f" rand_option5, attribute_stone, star_piece, mapname, make_flag) VALUES ({','.join('?' * 26)})",
                      [_old_row("a:0", card1="トリスカード"), _old_row("b:0", card3="豪傑")])
        c.commit()
        c.close()

    def _rows(self, conn):
        return [tuple(r) for r in conn.execute(
            "SELECT trade_key, has_card, has_enchant, card_status, card_value, adjusted_unit_price"
            " FROM trades ORDER BY trade_key")]

    def test_migrates_old_db(self):
        self._make_old_db()
        conn = connect(self.path)
        self.assertEqual(self._rows(conn), [("a:0", 1, 0, "pending", None, None),
                                            ("b:0", 0, 1, "none", None, None)])
        conn.close()

    def test_migration_idempotent(self):
        self._make_old_db()
        connect(self.path).close()
        conn = connect(self.path)
        conn.execute("UPDATE trades SET card_status = 'ok' WHERE trade_key = 'a:0'")
        conn.commit()
        conn.close()
        conn = connect(self.path)
        self.assertEqual(self._rows(conn)[0][3], "ok")
        conn.close()


class MigrationAtomicTest(CardColumnsTest):
    def test_interrupted_backfill_is_redone(self):
        from unittest import mock
        import rotracker.db as db

        self._make_old_db()
        with mock.patch.object(db, "slot_flags", side_effect=RuntimeError("killed")):
            with self.assertRaises(RuntimeError):
                connect(self.path)
        conn = connect(self.path)
        self.assertEqual(self._rows(conn), [("a:0", 1, 0, "pending", None, None),
                                            ("b:0", 0, 1, "none", None, None)])
        conn.close()

    def test_migration_after_lock_wait_does_not_redo_backfill(self):
        import sqlite3
        import rotracker.db as db

        self._make_old_db()
        with closing(sqlite3.connect(self.path)) as c:
            old_cols = [tuple(r) for r in c.execute("PRAGMA table_info(trades)")]
        conn = connect(self.path)  # the other process migrates first ...
        conn.execute("UPDATE trades SET card_status = 'ok' WHERE trade_key = 'a:0'")
        conn.commit()

        class SawOldSchema:
            """Connection whose first schema check still shows the old columns."""
            def __init__(self, real):
                self.real, self.first = real, True

            def execute(self, sql, *a):
                if sql.startswith("PRAGMA table_info") and self.first:
                    self.first = False
                    return iter(old_cols)
                return self.real.execute(sql, *a)

            def __getattr__(self, name):
                return getattr(self.real, name)

        db._migrate(SawOldSchema(conn))  # ... then this one gets the lock
        self.assertEqual(self._rows(conn)[0][3], "ok")
        conn.close()
