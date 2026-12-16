import tempfile
import threading
import unittest
from pathlib import Path

from rotracker.config import ConfigError
from rotracker.db import RunRecord, connect, record_run
from rotracker.items import (
    ItemNotFound, ItemRemoved, ack_gaps, add_item, due_items, get_item,
    import_config_if_empty, list_items, open_item, pause_stale, remove_item,
)

NOW = "2026-12-13T12:00:00"
T1, T2, T3, T4 = ("2026-12-13T12:00:01", "2026-12-13T12:00:02",
                  "2026-12-13T12:00:03", "2026-12-13T12:00:04")


class ItemsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.conn = connect(self.dir / "t.db")
        self.addCleanup(self.conn.close)

    def cfg_with(self, ids, text=None):
        p = self.dir / "config.yaml"
        if text is None:
            text = "items:\n" + "".join(f"  - id: {i}\n    memo: m{i}\n" for i in ids)
        p.write_text(text, encoding="utf-8")
        return p

    def test_ack_gaps_never_goes_back_or_past_the_item_runs(self):
        conn = self.conn
        add_item(conn, 1, None, NOW)
        for item_id in (1, 1, 2):  # run ids 1, 2 (item 1) and 3 (item 2)
            record_run(conn, RunRecord(NOW, item_id, "ok", 1000, 0, 0, "possible_gap", None))
        seen = lambda: get_item(conn, 1)["gap_ack_run_id"]
        self.assertIsNone(seen())
        ack_gaps(conn, 1, 999)
        self.assertEqual(seen(), 2)
        ack_gaps(conn, 1, 1)
        self.assertEqual(seen(), 2)
        with self.assertRaises(ItemNotFound):
            ack_gaps(conn, 2, 3)

    def test_import_keeps_order_and_fills_from_fetch_runs(self):
        conn = self.conn
        record_run(conn, RunRecord("2026-12-13T09:00:00", 480188, "ok", 1000, 5, 0, "none", None))
        record_run(conn, RunRecord("2026-12-13T12:00:00", 480188, "error", 0, 0, 0, "none", "x"))
        n = import_config_if_empty(conn, self.cfg_with([27324, 480188, 470390]), NOW)
        self.assertEqual(n, 3)
        self.assertEqual([r["item_id"] for r in list_items(conn)], [27324, 480188, 470390])
        r = get_item(conn, 480188)
        self.assertEqual((r["last_attempt_at"], r["last_attempt_ok"], r["last_success_at"],
                          r["interval_hours"], r["next_due_at"], r["last_viewed_at"], r["name"]),
                         ("2026-12-13T12:00:00", 0, "2026-12-13T09:00:00", 3, NOW, NOW, None))
        r = get_item(conn, 27324)
        self.assertEqual((r["last_attempt_at"], r["last_attempt_ok"], r["last_success_at"]),
                         (None, None, None))

    def test_import_only_once(self):
        p = self.cfg_with([1, 2])
        self.assertEqual(import_config_if_empty(self.conn, p, NOW), 2)
        self.assertEqual(import_config_if_empty(self.conn, p, NOW), 0)

    def test_import_missing_file_returns_zero(self):
        self.assertEqual(import_config_if_empty(self.conn, self.dir / "none.yaml", NOW), 0)

    def test_import_broken_config_raises(self):
        with self.assertRaises(ConfigError):
            import_config_if_empty(self.conn, self.cfg_with([], text="items: []\n"), NOW)
        self.assertEqual(list_items(self.conn), [])

    def test_add_new_and_readd_removed_goes_last(self):
        conn = self.conn
        self.assertEqual(add_item(conn, 1, "a", T1), "new")
        add_item(conn, 2, "b", T2)
        remove_item(conn, 1, T3)
        self.assertEqual(add_item(conn, 1, "a", T4), "removed")
        self.assertEqual([r["item_id"] for r in list_items(conn)], [2, 1])
        r = get_item(conn, 1)
        self.assertEqual((r["status"], r["resumed_at"], r["last_viewed_at"], r["removed_at"], r["added_at"]),
                         ("active", T4, T4, None, T4))

    def test_add_active_or_paused_keeps_order(self):
        conn = self.conn
        add_item(conn, 1, "a", T1)
        add_item(conn, 2, "b", T2)
        self.assertEqual(add_item(conn, 1, "a2", T3), "active")
        r = get_item(conn, 1)
        self.assertEqual((r["added_at"], r["last_viewed_at"], r["name"], r["resumed_at"]),
                         (T1, T3, "a2", None))
        with conn:
            conn.execute("UPDATE items SET status='paused', paused_at=? WHERE item_id=2", (T3,))
        self.assertEqual(add_item(conn, 2, None, T4), "paused")
        r = get_item(conn, 2)
        self.assertEqual((r["status"], r["added_at"], r["resumed_at"], r["paused_at"], r["name"]),
                         ("active", T2, T4, None, "b"))
        self.assertEqual([r["item_id"] for r in list_items(conn)], [1, 2])

    def test_open(self):
        conn = self.conn
        with self.assertRaises(ItemNotFound):
            open_item(conn, 99, T1)
        add_item(conn, 1, None, T1)
        self.assertEqual(open_item(conn, 1, T2), "active")
        r = get_item(conn, 1)
        self.assertEqual((r["last_viewed_at"], r["resumed_at"]), (T2, None))
        remove_item(conn, 1, T2)
        with self.assertRaises(ItemRemoved):
            open_item(conn, 1, T3)
        self.assertEqual(get_item(conn, 1)["last_viewed_at"], T2)
        add_item(conn, 3, None, T1)
        with conn:
            conn.execute("UPDATE items SET status='paused', paused_at=? WHERE item_id=3", (T2,))
        self.assertEqual(open_item(conn, 3, T4), "paused")
        r = get_item(conn, 3)
        self.assertEqual((r["status"], r["resumed_at"], r["last_viewed_at"], r["paused_at"]),
                         ("active", T4, T4, None))

    def test_remove_idempotent_and_unknown(self):
        conn = self.conn
        with self.assertRaises(ItemNotFound):
            remove_item(conn, 1, T1)
        add_item(conn, 1, None, T1)
        remove_item(conn, 1, T2)
        remove_item(conn, 1, T3)
        r = get_item(conn, 1)
        self.assertEqual((r["status"], r["removed_at"]), ("removed", T2))

    def test_pause_stale_after_60_days(self):
        conn = self.conn
        add_item(conn, 1, None, "2026-10-14T12:00:00")  # exactly 60 days before NOW
        add_item(conn, 2, None, "2026-10-14T12:00:01")
        self.assertEqual(pause_stale(conn, NOW), [1])
        r = get_item(conn, 1)
        self.assertEqual((r["status"], r["paused_at"]), ("paused", NOW))
        self.assertEqual(get_item(conn, 2)["status"], "active")

    def test_due_items(self):
        conn = self.conn
        for i, t in enumerate([T1, T2, T3, T4], start=1):
            add_item(conn, i, None, t)
        with conn:
            conn.execute("UPDATE items SET next_due_at='2026-12-13T12:15:00' WHERE item_id=2")
            conn.execute("UPDATE items SET next_due_at='2026-12-13T12:15:01' WHERE item_id=3")
            conn.execute("UPDATE items SET status='paused' WHERE item_id=4")
        self.assertEqual(due_items(conn, NOW), [1, 2])

    def test_due_items_caps_by_last_attempt(self):
        conn = self.conn
        add_item(conn, 1, None, T1)
        add_item(conn, 2, None, T2)
        with conn:
            conn.execute("UPDATE items SET next_due_at='2026-12-14T06:00:00'")
            conn.execute("UPDATE items SET last_attempt_at='2026-12-13T06:00:00' WHERE item_id=1")
            # Tried an hour ago; its old success must not make it due.
            conn.execute("UPDATE items SET last_attempt_at='2026-12-13T11:00:00', "
                         "last_success_at='2026-12-12T00:00:00' WHERE item_id=2")
        self.assertEqual(due_items(conn, NOW), [1])


if __name__ == "__main__":
    unittest.main()


class ConcurrentFirstInsertTest(unittest.TestCase):
    def test_simultaneous_adds_of_a_new_item_do_not_raise(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.db"
            connect(path).close()
            n = 6
            barrier = threading.Barrier(n)
            results, errors = [], []

            def worker():
                conn = connect(path)
                try:
                    barrier.wait()
                    results.append(add_item(conn, 777, None, NOW))
                except Exception as e:  # noqa: BLE001 - the test reports any failure
                    errors.append(e)
                finally:
                    conn.close()

            threads = [threading.Thread(target=worker) for _ in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(sorted(results), ["active"] * (n - 1) + ["new"])

    def test_simultaneous_imports_insert_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.db"
            connect(path).close()
            cfg = Path(d) / "config.yaml"
            cfg.write_text("items:\n  - id: 1\n    memo: a\n  - id: 2\n    memo: b\n", encoding="utf-8")
            n = 4
            barrier = threading.Barrier(n)
            counts, errors = [], []

            def worker():
                conn = connect(path)
                try:
                    barrier.wait()
                    counts.append(import_config_if_empty(conn, cfg, NOW))
                except Exception as e:  # noqa: BLE001
                    errors.append(e)
                finally:
                    conn.close()

            threads = [threading.Thread(target=worker) for _ in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(sorted(counts), [0] * (n - 1) + [2])
