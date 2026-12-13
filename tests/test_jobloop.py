import threading
import time
import unittest

from rotracker.jobloop import JobLoop


def wait_for(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.005)
    return pred()


class JobLoopTest(unittest.TestCase):
    def test_first_run_after_delay_then_interval(self):
        times = []
        loop = JobLoop(lambda: times.append(time.monotonic()), first_delay=0.05, interval=0.1)
        t0 = time.monotonic()
        loop.start()
        self.assertTrue(loop.running)
        time.sleep(0.35)
        loop.stop()
        self.assertFalse(loop.running)
        self.assertIn(len(times), (3, 4))
        self.assertGreaterEqual(times[0] - t0, 0.04)

    def test_stop_returns_while_run_blocked(self):
        entered, release = threading.Event(), threading.Event()
        count = []

        def run_once():
            count.append(1)
            entered.set()
            release.wait(5)

        loop = JobLoop(run_once, first_delay=0.01, interval=0.05)
        self.addCleanup(release.set)
        loop.start()
        self.assertTrue(entered.wait(3))
        t = time.monotonic()
        loop.stop()
        self.assertLess(time.monotonic() - t, 0.1)
        release.set()
        time.sleep(0.2)
        self.assertEqual(len(count), 1)

    def test_run_now_skips_when_running(self):
        entered, release = threading.Event(), threading.Event()
        count = []

        def run_once():
            count.append(1)
            entered.set()
            release.wait(5)

        loop = JobLoop(run_once, first_delay=60, interval=3600)
        self.addCleanup(release.set)
        self.assertTrue(loop.run_now())
        self.assertTrue(entered.wait(3))
        self.assertFalse(loop.run_now())
        release.set()
        self.assertTrue(wait_for(lambda: loop.run_now()))
        self.assertTrue(wait_for(lambda: len(count) == 2))

    def test_restart_after_stop_while_running(self):
        entered, release = threading.Event(), threading.Event()
        lock = threading.Lock()
        state = {"active": 0, "max": 0, "runs": 0}

        def run_once():
            with lock:
                state["active"] += 1
                state["max"] = max(state["max"], state["active"])
                state["runs"] += 1
                first = state["runs"] == 1
            if first:
                entered.set()
                release.wait(5)
            with lock:
                state["active"] -= 1

        loop = JobLoop(run_once, first_delay=0.01, interval=0.05)
        self.addCleanup(release.set)
        self.addCleanup(loop.stop)
        loop.start()
        self.assertTrue(entered.wait(3))
        loop.stop()
        loop.start()
        time.sleep(0.3)  # several intervals while the old run is held
        self.assertEqual(state["runs"], 1)
        release.set()
        self.assertTrue(wait_for(lambda: state["runs"] >= 3))
        self.assertEqual(state["max"], 1)

    def test_exception_does_not_kill_loop(self):
        count = []

        def run_once():
            count.append(1)
            raise RuntimeError("boom")

        loop = JobLoop(run_once, first_delay=0.01, interval=0.03)
        self.addCleanup(loop.stop)
        with self.assertLogs("rotracker", "ERROR"):
            loop.start()
            self.assertTrue(wait_for(lambda: len(count) >= 3))
            loop.stop()

    def test_start_twice_does_nothing(self):
        count = []
        loop = JobLoop(lambda: count.append(1), first_delay=0.01, interval=0.05)
        self.addCleanup(loop.stop)
        loop.start()
        loop.start()
        time.sleep(0.12)
        loop.stop()
        self.assertLessEqual(len(count), 3)


if __name__ == "__main__":
    unittest.main()
