import unittest

from rotracker.mutexes import APP, FETCH, SETUP, FakeMutexes, WinMutexes, held_then_setup_absent


class MutexesTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(APP, "Local\\ROMarketTracker")
        self.assertEqual(FETCH, "Local\\ROMarketTrackerFetch")
        self.assertEqual(SETUP, "Local\\ROMarketTrackerSetup")

    def test_held_then_setup_absent_order(self):
        m = FakeMutexes()
        h = held_then_setup_absent(m, FETCH)
        self.assertIsNot(h, False)
        self.assertEqual(m.held, [FETCH])  # own first
        self.assertEqual(m.calls, [("hold", FETCH), ("exists", SETUP)])
        self.assertEqual(m.released, [])

    def test_setup_present_releases_own(self):
        m = FakeMutexes(present={SETUP})
        self.assertIs(held_then_setup_absent(m, FETCH), False)
        self.assertEqual(m.released, [FETCH])
        self.assertEqual(m.calls, [("hold", FETCH), ("exists", SETUP), ("release", FETCH)])

    def test_fake_release_records(self):
        m = FakeMutexes()
        m.release(m.hold(APP))
        self.assertEqual(m.released, [APP])

    @unittest.skipIf(__import__("os").name == "nt", "non-Windows behavior")
    def test_win_mutexes_off_windows(self):
        m = WinMutexes()
        self.assertIsNone(m.hold(FETCH))
        self.assertFalse(m.exists(FETCH))
        m.release(None)


if __name__ == "__main__":
    unittest.main()
