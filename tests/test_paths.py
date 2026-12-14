import unittest
from pathlib import Path

from rotracker.paths import app_paths


class PathsTest(unittest.TestCase):
    def test_frozen_uses_localappdata(self):
        p = app_paths(True, {"LOCALAPPDATA": "C:/X"})
        base = Path("C:/X/ROMarketTracker")
        self.assertEqual(p.data_dir, base)
        self.assertEqual(p.db, base / "market.db")
        self.assertEqual(p.log_dir, base / "logs")
        self.assertEqual(p.settings, base / "settings.json")
        self.assertEqual(p.app_json, base / "app.json")

    def test_dev_paths(self):
        p = app_paths(False, {})
        self.assertEqual(p.data_dir, Path("data"))
        self.assertEqual(p.db, Path("data/market.db"))
        self.assertEqual(p.log_dir, Path("logs"))
        self.assertEqual(p.settings, Path("data/settings.json"))
        self.assertEqual(p.app_json, Path("data/app.json"))

    def test_updates_dir_is_property_under_data_dir(self):
        p = app_paths(True, {"LOCALAPPDATA": "C:/X"})
        self.assertEqual(p.updates_dir, Path("C:/X/ROMarketTracker/updates"))
        self.assertEqual(app_paths(False, {}).updates_dir, Path("data/updates"))


if __name__ == "__main__":
    unittest.main()
