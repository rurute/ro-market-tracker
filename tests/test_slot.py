import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

from rotracker import db
from rotracker.api import FetchError
from rotracker.slot import RequestSlot, SlotBusy, new_holder, run_with_slot

FAST = dict(lease=0.3, renew_every=0.1, gap=0.05, poll=0.01)


class SlotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "market.db"
        db.connect(self.path).close()
        self.slots = []

    def tearDown(self):
        for s in self.slots:
            s.release(sent=False)
        self.tmp.cleanup()

    def slot(self, holder, **kw):
        s = RequestSlot(self.path, holder, **dict(FAST, **kw))
        self.slots.append(s)
        return s

    def row(self):
        conn = sqlite3.connect(self.path)
        try:
            return conn.execute(
                "SELECT holder, expires_at, next_allowed_at FROM request_slot WHERE id = 1").fetchone()
        finally:
            conn.close()

    def test_two_threads_never_overlap_and_keep_gap(self):
        intervals, errors = [], []
        lock = threading.Lock()

        def worker(name):
            # A lease long enough that a stalled CI machine cannot let it expire mid-hold:
            # an expired lease lets the other thread take the slot without the gap, by design.
            s = self.slot(name, lease=5.0, renew_every=1.0)
            try:
                for _ in range(5):
                    self.assertTrue(s.acquire(5))
                    start = time.time()
                    time.sleep(0.05)
                    end = time.time()
                    with lock:
                        intervals.append((start, end))
                    s.release(sent=True)
            except Exception as e:  # pragma: no cover - surfaced below
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(n,)) for n in ("a", "b")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        intervals.sort()
        self.assertEqual(len(intervals), 10)
        for (s1, e1), (s2, _e2) in zip(intervals, intervals[1:]):
            self.assertGreaterEqual(s2, e1 + 0.05)

    def test_two_connections_concurrently(self):
        errors, got = [], []
        barrier = threading.Barrier(4)

        def worker(name):
            s = self.slot(name)
            try:
                barrier.wait()
                for _ in range(3):
                    if s.acquire(5):
                        got.append(name)
                        s.release(sent=False)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(f"h{i}",)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(got), 12)

    def test_wait_max_gives_up(self):
        a, b = self.slot("a"), self.slot("b")
        self.assertTrue(a.acquire(1))
        t0 = time.time()
        self.assertFalse(b.acquire(0.05))
        self.assertLess(time.time() - t0, 1.0)
        self.assertEqual(self.row()[0], "a")

    def test_release_without_send_keeps_next_allowed(self):
        a, b = self.slot("a"), self.slot("b")
        self.assertTrue(a.acquire(1))
        a.release(sent=False)
        holder, expires, next_allowed = self.row()
        self.assertIsNone(holder)
        self.assertIsNone(expires)
        self.assertEqual(next_allowed, 0)
        self.assertTrue(b.acquire(0))

    def test_release_with_send_sets_gap(self):
        # A 1 s gap here (not FAST's 0.05 s): a slow CI runner can take longer than 0.05 s
        # between release() and the next acquire(0).
        a, b = self.slot("a", gap=1.0), self.slot("b", gap=1.0)
        self.assertTrue(a.acquire(1))
        before = time.time()
        a.release(sent=True)
        self.assertGreaterEqual(self.row()[2], before + 1.0)
        self.assertFalse(b.acquire(0))
        self.assertTrue(b.acquire(2))

    def test_release_when_not_holder_writes_nothing(self):
        a, b = self.slot("a"), self.slot("b")
        self.assertTrue(a.acquire(1))
        before = self.row()
        b.release(sent=True)
        self.assertEqual(self.row(), before)

    def test_lease_renewed_while_held(self):
        a, b = self.slot("a"), self.slot("b")
        self.assertTrue(a.acquire(1))
        time.sleep(0.6)  # longer than lease
        self.assertFalse(b.acquire(0.05))

    def test_expired_slot_taken_after_crash(self):
        a, b = self.slot("a"), self.slot("b")
        self.assertTrue(a.acquire(1))
        a._stop_renewal_for_test()  # simulate a dead process
        time.sleep(0.35)
        self.assertTrue(b.acquire(0.3))
        self.assertEqual(self.row()[0], "b")

    def test_renewal_extends_item_lock(self):
        # A long lease: on a stalled machine FAST's 0.3 s could run out before the first renewal.
        a = self.slot("a", lease=10.0)
        self.assertTrue(a.acquire(1))
        first = a.expires_at()
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO items (item_id, status, added_at, fetching_until, fetching_holder) "
                    "VALUES (1, 'active', 'x', ?, 'a'), (2, 'active', 'x', 5.0, 'other')", (first,))
            # Wait for a renewal, however late the thread runs. It updates the DB first, then expires_at().
            deadline = time.monotonic() + 5
            while True:
                mine = conn.execute("SELECT fetching_until FROM items WHERE item_id = 1").fetchone()[0]
                if (mine > first and a.expires_at() > first) or time.monotonic() > deadline:
                    break
                time.sleep(0.01)
            other = conn.execute("SELECT fetching_until FROM items WHERE item_id = 2").fetchone()[0]
        finally:
            conn.close()
        self.assertGreater(mine, first)
        self.assertGreater(a.expires_at(), first)
        self.assertEqual(other, 5.0)

    def test_run_with_slot(self):
        a, b = self.slot("a"), self.slot("b")
        self.assertEqual(run_with_slot(a, 1, lambda x, y: x + y, 2, 3), 5)
        self.assertIsNone(self.row()[0])
        self.assertGreater(self.row()[2], 0)

        def boom():
            raise ValueError("x")
        time.sleep(0.1)
        with self.assertRaises(ValueError):
            run_with_slot(a, 1, boom)
        self.assertIsNone(self.row()[0])

        time.sleep(0.1)
        self.assertTrue(b.acquire(1))
        with self.assertRaises(SlotBusy) as cm:
            run_with_slot(a, 0.05, lambda: None)
        self.assertIsInstance(cm.exception, FetchError)

    def test_new_holder(self):
        h1, h2 = new_holder(), new_holder()
        self.assertNotEqual(h1, h2)
        pid, tid, suffix = h1.split("-")
        self.assertEqual(int(pid), __import__("os").getpid())
        self.assertEqual(int(tid), threading.get_ident())
        self.assertEqual(len(suffix), 6)


if __name__ == "__main__":
    unittest.main()
