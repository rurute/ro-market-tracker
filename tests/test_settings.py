import json
import tempfile
import threading
import unittest
from pathlib import Path

from rotracker.settings import MODES, Settings, SettingsStore


class SettingsStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "settings.json"
        self.store = SettingsStore(self.path)

    def test_defaults_when_missing(self):
        s = self.store.load()
        self.assertEqual(s, Settings())
        self.assertEqual(s.mode, "tray")
        self.assertIs(s.autostart, False)
        self.assertEqual(s.window_size, (1280, 860))
        self.assertEqual(MODES, ("tray", "scheduler", "manual"))

    def test_round_trip(self):
        s = Settings(mode="scheduler", autostart=True, window_size=(900, 700))
        self.store.save(s)
        self.assertEqual(self.store.load(), s)

    def test_save_creates_parent(self):
        store = SettingsStore(self.dir / "a" / "b" / "settings.json")
        store.save(Settings())
        self.assertTrue((self.dir / "a" / "b" / "settings.json").exists())

    def test_corrupt_file_moved_to_bad(self):
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertLogs("rotracker.settings", level="WARNING"):
            s = self.store.load()
        self.assertEqual(s, Settings())
        self.assertTrue((self.dir / "settings.json.bad").exists())
        self.assertFalse(self.path.exists())

    def test_unknown_mode_falls_back(self):
        self.path.write_text('{"mode": "daemon"}', encoding="utf-8")
        with self.assertLogs("rotracker.settings", level="WARNING"):
            s = self.store.load()
        self.assertEqual(s.mode, "tray")
        self.assertTrue((self.dir / "settings.json.bad").exists())

    def test_wrong_type_falls_back(self):
        self.path.write_text('{"autostart": "yes"}', encoding="utf-8")
        with self.assertLogs("rotracker.settings", level="WARNING"):
            s = self.store.load()
        self.assertEqual(s, Settings())
        self.assertTrue((self.dir / "settings.json.bad").exists())

    def test_non_utf8_file_moved_to_bad(self):
        self.path.write_bytes(b"\xff\xfe\x00")
        with self.assertLogs("rotracker.settings", level="WARNING"):
            s = self.store.load()
        self.assertEqual(s, Settings())
        self.assertTrue((self.dir / "settings.json.bad").exists())

    def test_utf8_bom_accepted(self):
        self.path.write_bytes(b'\xef\xbb\xbf{"mode": "manual"}')
        self.assertEqual(self.store.load().mode, "manual")
        self.assertFalse((self.dir / "settings.json.bad").exists())

    def test_missing_key_keeps_others(self):
        self.path.write_text('{"mode": "manual"}', encoding="utf-8")
        s = self.store.load()
        self.assertEqual(s.mode, "manual")
        self.assertIs(s.autostart, False)
        self.assertEqual(s.window_size, (1280, 860))
        self.assertFalse((self.dir / "settings.json.bad").exists())

    def test_concurrent_updates(self):
        def a():
            for i in range(50):
                self.store.update(window_size=(1000 + i, 800))

        def b():
            for _ in range(50):
                self.store.update(mode="manual")

        ts = [threading.Thread(target=a), threading.Thread(target=b)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        s = self.store.load()
        self.assertEqual(s.mode, "manual")
        self.assertEqual(s.window_size, (1049, 800))

    def test_no_tmp_left(self):
        self.store.save(Settings())
        self.store.update(mode="manual")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["settings.json"])
        json.loads(self.path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
