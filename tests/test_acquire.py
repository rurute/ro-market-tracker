import logging
import sqlite3
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from rotracker import acquire
from rotracker.acquire import attempt_item
from rotracker.db import connect
from rotracker.items import add_item, get_item, remove_item
from rotracker.schedule import item_alert
from rotracker.slot import RequestSlot
from tests.helpers import FixtureGet, fixture_rows, seed_trade

ITEM = 25865
FAST = dict(lease=1.0, renew_every=0.1, gap=0, poll=0.005)


def new_rows(n):
    base = fixture_rows(ITEM)
    return [dict(base[i], log_date=f"2026-12-14 00:{i // 60:02d}:{i % 60:02d}.000") for i in range(n)]


class AttemptTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "market.db"
        self.conn = connect(self.path)
        add_item(self.conn, ITEM, None, "2026-12-13T08:00:00")
        self.others = []
        # Expected fetch warnings/errors stay out of the test output.
        self.quiet = logging.NullHandler()
        logging.getLogger("rotracker.fetch").addHandler(self.quiet)

    def tearDown(self):
        logging.getLogger("rotracker.fetch").removeHandler(self.quiet)
        for s in self.others:
            s.release(sent=False)
        self.conn.close()
        self._tmp.cleanup()

    def attempt(self, source="job", attempt_time=None, now="2026-12-13T12:00:00", get=None,
                wait_max=1.0, slot_kwargs=None, clock=time.time):
        self.get = get if get is not None else FixtureGet()
        return attempt_item(
            self.conn, self.path, ITEM, source=source, attempt_time=attempt_time,
            now=now if callable(now) else (lambda: now), wait_max=wait_max, get=self.get,
            sleep=lambda s: None, clock=clock, slot_kwargs=slot_kwargs or FAST)

    def hold_slot(self):
        other = RequestSlot(self.path, "other-holder", **FAST)
        self.assertTrue(other.acquire(1))
        self.others.append(other)
        return other

    def set_item(self, **cols):
        sets = ", ".join(f"{k} = ?" for k in cols)
        with self.conn:
            self.conn.execute(f"UPDATE items SET {sets} WHERE item_id = ?", (*cols.values(), ITEM))

    def slot_row(self):
        return tuple(self.conn.execute(
            "SELECT holder, next_allowed_at FROM request_slot WHERE id = 1").fetchone())

    def runs(self):
        return self.conn.execute("SELECT * FROM fetch_runs ORDER BY id").fetchall()

    def test_screen_recent_attempt_returns_without_slot(self):
        self.set_item(last_attempt_at="2026-12-13T11:00:00")
        self.hold_slot()  # if the slot were tried, this would answer "crowded"
        out = self.attempt(source="screen", wait_max=0.05)
        self.assertEqual((out.fetched, out.run, out.note), (False, None, "recent"))
        self.assertEqual(self.get.calls, [])
        self.assertEqual(self.slot_row()[0], "other-holder")
        self.assertEqual(get_item(self.conn, ITEM)["last_attempt_at"], "2026-12-13T11:00:00")

    def test_job_skips_item_removed_after_listing(self):
        remove_item(self.conn, ITEM, "2026-12-13T11:00:00")
        out = self.attempt(source="job", attempt_time="2026-12-13T12:00:00")
        self.assertEqual((out.fetched, out.run, out.note), (False, None, "inactive"))
        self.assertEqual(self.get.calls, [])
        self.assertEqual(self.runs(), [])
        self.assertEqual(get_item(self.conn, ITEM)["status"], "removed")
        self.assertIsNone(get_item(self.conn, ITEM)["last_attempt_at"])
        self.assertIsNone(self.slot_row()[0])  # slot released

    def test_job_uses_given_attempt_time(self):
        out = self.attempt(source="job", attempt_time="2026-12-13T12:00:00", now="2026-12-13T12:07:00")
        self.assertTrue(out.fetched)
        self.assertIsNone(out.note)
        r = get_item(self.conn, ITEM)
        self.assertEqual(r["last_attempt_at"], "2026-12-13T12:00:00")
        self.assertEqual(tuple(self.conn.execute(
            "SELECT run_started_at, source FROM fetch_runs").fetchone()),
            ("2026-12-13T12:00:00", "job"))

    def test_screen_records_send_time_and_source(self):
        out = self.attempt(source="screen", now="2026-12-13T12:07:00")
        self.assertEqual((out.fetched, out.note, out.run.source), (True, None, "screen"))
        self.assertEqual(get_item(self.conn, ITEM)["last_attempt_at"], "2026-12-13T12:07:00")
        self.assertEqual(tuple(self.conn.execute(
            "SELECT run_started_at, source FROM fetch_runs").fetchone()),
            ("2026-12-13T12:07:00", "screen"))
        self.assertEqual(self.get.calls, [ITEM])

    def test_success_sets_interval_and_due(self):
        out = self.attempt(attempt_time="2026-12-13T12:00:00")
        self.assertEqual((out.run.status, out.run.inserted), ("ok", 1000))
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_attempt_ok"], r["last_success_at"], r["interval_hours"],
                          r["next_due_at"], r["rate_per_hour"]),
                         (1, "2026-12-13T12:00:00", 3.0, "2026-12-13T15:00:00", None))
        self.assertEqual((r["fetching_holder"], r["fetching_until"]), (None, None))
        self.assertEqual(self.slot_row()[0], None)

        out = self.attempt(attempt_time="2026-12-13T15:00:00",
                           get=FixtureGet({ITEM: new_rows(100)}))
        self.assertEqual(out.run.inserted, 100)
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_success_at"], r["interval_hours"], r["next_due_at"]),
                         ("2026-12-13T15:00:00", 9.0, "2026-12-14T00:00:00"))
        self.assertAlmostEqual(r["rate_per_hour"], 100 / 3)

    def test_failure_sets_due_3h_later_and_keeps_interval(self):
        self.attempt(attempt_time="2026-12-13T12:00:00")
        self.attempt(attempt_time="2026-12-13T15:00:00", get=FixtureGet({ITEM: new_rows(100)}))
        down = urllib.error.URLError("network down")
        out = self.attempt(attempt_time="2026-12-14T00:00:00", get=FixtureGet({ITEM: down}))
        self.assertEqual((out.fetched, out.run.status), (True, "error"))
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_attempt_at"], r["last_attempt_ok"], r["next_due_at"]),
                         ("2026-12-14T00:00:00", 0, "2026-12-14T03:00:00"))
        self.assertEqual((r["interval_hours"], r["last_success_at"]), (9.0, "2026-12-13T15:00:00"))
        self.assertAlmostEqual(r["rate_per_hour"], 100 / 3)
        self.assertEqual(r["fetching_holder"], None)

    def test_gap_sets_3h(self):
        seed_trade(self.conn, ITEM, "2026-11-01 00:00:00.000")
        self.set_item(last_success_at="2026-12-12T12:00:00", interval_hours=24)
        out = self.attempt(attempt_time="2026-12-13T12:00:00")
        self.assertEqual(out.run.gap, "possible_gap")
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["interval_hours"], r["next_due_at"]), (3.0, "2026-12-13T15:00:00"))

    def test_rate_measured_from_resumed_at(self):
        self.set_item(last_success_at="2026-10-14T12:00:00", resumed_at="2026-12-13T09:00:00",
                      interval_hours=3)
        self.attempt(attempt_time="2026-12-13T12:00:00", get=FixtureGet({ITEM: new_rows(100)}))
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["interval_hours"], r["next_due_at"]), (9.0, "2026-12-13T21:00:00"))
        self.assertAlmostEqual(r["rate_per_hour"], 100 / 3)

    def test_slot_timeout_is_not_an_attempt(self):
        self.hold_slot()
        out = self.attempt(source="job", attempt_time="2026-12-13T12:00:00", wait_max=0.05)
        self.assertEqual((out.fetched, out.run, out.note), (False, None, "crowded"))
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_attempt_at"], r["fetching_holder"]), (None, None))
        self.assertEqual(self.get.calls, [])
        self.assertEqual(self.runs(), [])

    def test_busy_when_lock_held(self):
        self.set_item(fetching_holder="someone", fetching_until=time.time() + 100)
        out = self.attempt(source="screen")
        self.assertEqual((out.fetched, out.run, out.note), (False, None, "busy"))
        self.assertEqual(self.get.calls, [])
        self.assertEqual(self.slot_row(), (None, 0))  # released without "sent"
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_attempt_at"], r["fetching_holder"]), (None, "someone"))

        self.set_item(fetching_until=time.time() - 1)  # a stale mark does not block
        out = self.attempt(source="screen")
        self.assertEqual((out.fetched, out.note), (True, None))

    def test_recheck_guard_after_waiting(self):
        other = self.hold_slot()
        hooked = []

        def sleep(s):
            if not hooked:  # another path attempts the item while we wait for the slot
                hooked.append(True)
                c = sqlite3.connect(self.path)
                with c:
                    c.execute("UPDATE items SET last_attempt_at = '2026-12-13T11:59:00'")
                c.close()
                other.release(sent=False)
            time.sleep(s)

        out = self.attempt(source="screen", now="2026-12-13T12:00:00",
                           slot_kwargs=dict(FAST, sleep=sleep))
        self.assertTrue(hooked)
        self.assertEqual((out.fetched, out.run, out.note), (False, None, "recent"))
        self.assertEqual(self.get.calls, [])
        self.assertEqual(self.slot_row(), (None, 0))  # next_allowed_at unchanged
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_attempt_at"], r["fetching_holder"]), ("2026-12-13T11:59:00", None))

    def test_remove_during_fetch_keeps_removed(self):
        path = self.path

        class RemovingGet(FixtureGet):
            def __call__(self, url):
                c = connect(path)
                try:
                    remove_item(c, ITEM, "2026-12-13T12:00:30")
                finally:
                    c.close()
                return super().__call__(url)

        out = self.attempt(attempt_time="2026-12-13T12:00:00", get=RemovingGet())
        self.assertEqual(out.run.status, "ok")
        r = get_item(self.conn, ITEM)
        self.assertEqual(r["status"], "removed")
        self.assertEqual((r["last_success_at"], r["fetching_holder"]), ("2026-12-13T12:00:00", None))

    def test_unexpected_exception_recorded_once(self):
        with self.assertLogs("rotracker.acquire", "ERROR"):
            out = self.attempt(attempt_time="2026-12-13T12:00:00",
                               get=FixtureGet({ITEM: RuntimeError("boom")}))
        self.assertEqual((out.fetched, out.note), (True, None))
        self.assertEqual((out.run.status, out.run.error), ("error", "unexpected: boom"))
        runs = self.runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual((runs[0]["status"], runs[0]["error"], runs[0]["source"]),
                         ("error", "unexpected: boom", "job"))
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_attempt_ok"], r["next_due_at"], r["fetching_holder"],
                          r["fetching_until"]), (0, "2026-12-13T15:00:00", None, None))
        self.assertEqual(self.slot_row()[0], None)
        self.assertTrue(item_alert(r["status"], r["last_attempt_ok"], r["last_attempt_at"],
                                   r["resumed_at"], False))

    def test_exception_after_record_is_not_recorded_twice(self):
        with mock.patch.object(acquire, "next_interval_hours", side_effect=RuntimeError("calc")), \
                self.assertLogs("rotracker.acquire", "ERROR"):
            out = self.attempt(attempt_time="2026-12-13T12:00:00")
        self.assertEqual((out.fetched, out.note, out.run.status), (True, None, "ok"))
        runs = self.runs()
        self.assertEqual([x["status"] for x in runs], ["ok"])
        r = get_item(self.conn, ITEM)
        self.assertEqual((r["last_attempt_ok"], r["next_due_at"], r["fetching_holder"]),
                         (1, "2026-12-13T15:00:00", None))
        self.assertEqual(self.slot_row()[0], None)

    def test_guard_holds_across_paths(self):
        for first_get in (FixtureGet(), FixtureGet({ITEM: urllib.error.URLError("down")})):
            with self.subTest(first_ok=not first_get.overrides):
                self.set_item(last_attempt_at=None)
                out = self.attempt(source="screen", now="2026-12-13T12:00:00", get=first_get)
                self.assertTrue(out.fetched)
                for t in ("2026-12-13T12:00:01", "2026-12-13T13:00:00", "2026-12-13T14:44:59"):
                    out = self.attempt(source="screen", now=t)
                    self.assertEqual((out.fetched, out.note, self.get.calls), (False, "recent", []))
                    out = self.attempt(source="job", attempt_time=t, now=t)
                    self.assertEqual((out.fetched, out.note, self.get.calls), (False, "recent", []))
                out = self.attempt(source="screen", now="2026-12-13T14:45:00")
                self.assertEqual((out.fetched, self.get.calls), (True, [ITEM]))


if __name__ == "__main__":
    unittest.main()
