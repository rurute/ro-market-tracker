import tempfile
import unittest
from pathlib import Path

from rotracker.db import connect
from rotracker.items import add_item
from rotracker.jobs import run_job_logged
from tests.helpers import FixtureGet

T0 = "2026-12-13T12:00:00"
SLOT = {"gap": 0, "poll": 0.001}


class JobsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "market.db"
        conn = connect(self.db_path)
        add_item(conn, 25865, None, T0)
        conn.close()

    def run_logged(self, get, **kw):
        with self.assertLogs("rotracker", "INFO") as cm:
            code = run_job_logged(self.db_path, get=get, sleep=lambda s: None,
                                  now=lambda: T0, slot_kwargs=SLOT, **kw)
        return code, cm.output

    def test_run_job_logged_exit_codes(self):
        code, out = self.run_logged(FixtureGet())
        self.assertEqual(code, 0)
        self.assertTrue(any("fetch start" in l for l in out))
        self.assertTrue(any("fetch done: 1 ok, 0 error" in l for l in out))
        conn = connect(self.db_path)
        conn.execute("UPDATE items SET next_due_at = NULL, last_attempt_at = NULL")
        conn.commit()
        conn.close()
        code, _ = self.run_logged(FixtureGet({25865: b"<html>"}))
        self.assertEqual(code, 1)

    def test_run_start_is_used_as_job_start(self):
        self.run_logged(FixtureGet(), run_start="2026-12-13T09:00:00")
        conn = connect(self.db_path)
        try:
            started = [r[0] for r in conn.execute("SELECT started_at FROM job_runs")]
        finally:
            conn.close()
        self.assertEqual(started, ["2026-12-13T09:00:00"])


if __name__ == "__main__":
    unittest.main()
