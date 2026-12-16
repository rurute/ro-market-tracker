import unittest

from rotracker.schedule import (
    due_at, guard_allows, is_due, next_check_at, next_interval_hours, should_pause, item_overdue,
    item_alert, job_stale, three_hour_schedule_suspected,
)

T = "2026-12-13T12:00:00"


class ScheduleTest(unittest.TestCase):
    def test_guard(self):
        self.assertTrue(guard_allows(None, T))
        self.assertFalse(guard_allows("2026-12-13T09:15:01", T))
        self.assertTrue(guard_allows("2026-12-13T09:15:00", T))

    def test_is_due_uses_15_min_slack(self):
        self.assertTrue(is_due("2026-12-13T12:15:00", T))
        self.assertFalse(is_due("2026-12-13T12:15:01", T))
        self.assertTrue(is_due(None, T))

    def test_due_at(self):
        self.assertIsNone(due_at(None, T))
        self.assertEqual(due_at("2026-12-13T14:00:00", None), "2026-12-13T14:00:00")
        self.assertEqual(due_at("2026-12-13T14:00:00", "2026-12-13T11:00:00"), "2026-12-13T14:00:00")
        self.assertEqual(due_at("2026-12-14T11:00:00", "2026-12-13T11:00:00"), "2026-12-13T17:00:00")

    def test_next_check_at(self):
        last = "2026-12-13T11:21:07"  # checks run hourly from here; now is 12:00
        for due, expected in (
            (None, "2026-12-13T12:21:07"),
            ("2026-12-13T10:00:00", "2026-12-13T12:21:07"),
            ("2026-12-13T12:36:07", "2026-12-13T12:21:07"),  # within the 15-minute slack
            ("2026-12-13T12:36:08", "2026-12-13T13:21:07"),
            ("2026-12-13T14:21:07", "2026-12-13T14:21:07"),
            ("2026-12-13T23:50:00", "2026-12-14T00:21:07"),
        ):
            with self.subTest(due=due):
                self.assertEqual(next_check_at(due, last, T), expected)

    def test_next_check_at_unknown_when_the_check_is_late_or_never_ran(self):
        self.assertIsNone(next_check_at(None, "2026-12-13T11:00:00", T))
        self.assertIsNone(next_check_at(None, "2026-12-13T10:30:00", T))
        self.assertIsNone(next_check_at("2026-12-13T14:00:00", None, T))
        # A late check says nothing about an item that is due later.
        self.assertEqual(next_check_at("2026-12-13T14:00:00", "2026-12-13T10:30:00", T), "2026-12-13T14:30:00")

    def test_is_due_caps_an_old_long_interval(self):
        late = "2026-12-14T06:00:00"  # decided when the cap was 24 hours
        self.assertTrue(is_due(late, T, "2026-12-13T06:15:00"))
        self.assertFalse(is_due(late, T, "2026-12-13T06:15:01"))
        self.assertFalse(is_due(late, T, None))
        self.assertTrue(is_due(None, T, "2026-12-13T11:00:00"))

    def test_is_due_after_a_failure_waits_for_the_retry_time(self):
        self.assertFalse(is_due("2026-12-13T14:00:00", T, "2026-12-13T11:00:00"))

    def test_next_interval(self):
        self.assertEqual(next_interval_hours(200, "2026-12-13T09:00:00", T, "none"), 4.5)
        self.assertEqual(next_interval_hours(1000, "2026-12-13T09:00:00", T, "none"), 3)
        self.assertEqual(next_interval_hours(0, "2026-12-12T12:00:00", T, "none"), 6)
        self.assertEqual(next_interval_hours(5, "2026-12-12T12:00:00", T, "possible_gap"), 3)
        self.assertEqual(next_interval_hours(5, None, T, "none"), 3)
        self.assertEqual(next_interval_hours(5, T, T, "none"), 3)

    def test_should_pause_at_60_days(self):
        self.assertTrue(should_pause("2026-10-14T12:00:00", T))
        self.assertFalse(should_pause("2026-10-14T12:00:01", T))
        self.assertFalse(should_pause(None, T))

    def test_overdue(self):
        self.assertFalse(item_overdue("2026-12-13T00:00:00", 9, "2026-12-01T00:00:00", None, "2026-12-13T15:00:00"))
        self.assertTrue(item_overdue("2026-12-13T00:00:00", 9, "2026-12-01T00:00:00", None, "2026-12-13T15:00:01"))
        self.assertFalse(item_overdue(None, None, "2026-12-13T06:00:00", None, T))
        self.assertFalse(item_overdue("2026-09-01T00:00:00", 3, "2026-08-01T00:00:00", "2026-12-13T10:00:00", T))

    def test_alert(self):
        self.assertFalse(item_alert("paused", 0, T, None, True))
        self.assertTrue(item_alert("active", 0, T, None, False))
        self.assertFalse(item_alert("active", 0, "2026-09-01T00:00:00", "2026-12-13T10:00:00", False))
        self.assertTrue(item_alert("active", 1, T, None, True))

    def test_job_stale(self):
        self.assertFalse(job_stale(None, T))
        self.assertFalse(job_stale("2026-12-13T10:00:00", T))
        self.assertTrue(job_stale("2026-12-13T09:59:59", T))

    def test_three_hour_schedule(self):
        self.assertTrue(three_hour_schedule_suspected(["2026-12-13T12:00:00", "2026-12-13T09:00:00", "2026-12-13T06:00:00"]))
        self.assertFalse(three_hour_schedule_suspected(["2026-12-13T12:00:00", "2026-12-13T11:00:00", "2026-12-13T08:00:00"]))
        self.assertFalse(three_hour_schedule_suspected(["2026-12-13T12:00:00", "2026-12-13T09:00:00"]))


if __name__ == "__main__":
    unittest.main()
