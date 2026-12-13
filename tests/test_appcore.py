import json
import tempfile
import unittest
from pathlib import Path

from rotracker.appcore import (
    AppController, launched_from_temp, notify_existing, read_app_json, write_app_json,
)
from rotracker.paths import AppPaths
from rotracker.registrations import FakeBackend
from rotracker.settings import Settings, SettingsStore

EXE = r"C:\Apps\ROMarketTracker\ROMarketTracker.exe"


class FakeWindow:
    def __init__(self):
        self.calls = []

    def show(self):
        self.calls.append("show")

    def hide(self):
        self.calls.append("hide")

    def destroy(self):
        self.calls.append("destroy")


class FakeTray:
    def __init__(self):
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class FakeLoop:
    def __init__(self):
        self.running = False
        self.calls = []

    def start(self):
        self.running = True
        self.calls.append("start")

    def stop(self):
        self.running = False
        self.calls.append("stop")

    def run_now(self):
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        d = Path(self._td.name)
        self.paths = AppPaths(d, d / "market.db", d / "logs", d / "settings.json", d / "app.json")
        self.store = SettingsStore(self.paths.settings)
        self.loop = FakeLoop()
        self.trays = []
        self.opened = []

    def make_tray(self):
        t = FakeTray()
        self.trays.append(t)
        return t

    def ctl(self, mode="tray", autostart=False, backend=None):
        self.store.save(Settings(mode=mode, autostart=autostart))
        if backend is None:
            backend = FakeBackend()
        self.backend = backend
        c = AppController(self.paths, self.store, backend, EXE, self.loop, self.make_tray, self.opened.append)
        c.window = FakeWindow()
        return c


class StartupTests(Base):
    def test_startup_tray_minimized_hides_window_and_starts_tray_and_loop(self):
        c = self.ctl("tray")
        self.assertFalse(c.startup(True))
        self.assertTrue(self.loop.running)
        self.assertEqual(len(self.trays), 1)
        self.assertTrue(self.trays[0].started)

    def test_startup_manual_ignores_minimized(self):
        c = self.ctl("manual")
        self.assertTrue(c.startup(True))
        self.assertTrue(self.loop.running)
        self.assertEqual(self.trays, [])

    def test_startup_scheduler_no_loop(self):
        c = self.ctl("scheduler")
        self.assertTrue(c.startup(True))
        self.assertEqual(self.loop.calls, [])
        self.assertEqual(self.trays, [])

    def test_startup_reconcile_warning_kept(self):
        c = self.ctl("tray", backend=FakeBackend(task="old", fail={"delete_task"}))
        c.startup(False)
        self.assertEqual(len(c.warnings), 1)
        self.assertEqual(c.hooks().get_settings()["warnings"], c.warnings)


class SwitchTests(Base):
    def test_switch_tray_to_scheduler_stops_tray_and_loop(self):
        c = self.ctl("tray")
        c.startup(False)
        r = c.hooks().set_settings("scheduler", False)
        self.assertTrue(r["ok"])
        self.assertFalse(self.loop.running)
        self.assertTrue(self.trays[0].stopped)
        self.assertEqual(self.store.load().mode, "scheduler")

    def test_switch_scheduler_to_tray_creates_new_tray(self):
        c = self.ctl("tray")
        c.startup(False)
        c.hooks().set_settings("scheduler", False)
        r = c.hooks().set_settings("tray", False)
        self.assertTrue(r["ok"])
        self.assertEqual(len(self.trays), 2)
        self.assertTrue(self.trays[1].started)
        self.assertTrue(self.loop.running)

    def test_switch_failure_keeps_runtime(self):
        c = self.ctl("tray")
        c.startup(False)
        c.backend.fail.add("create_task")
        r = c.hooks().set_settings("scheduler", False)
        self.assertFalse(r["ok"])
        self.assertTrue(r["error"])
        self.assertTrue(self.loop.running)
        self.assertFalse(self.trays[0].stopped)
        self.assertEqual(len(self.trays), 1)

    def test_switch_warnings_merged(self):
        c = self.ctl("tray", backend=FakeBackend(task="old", fail={"delete_task"}))
        c.startup(False)
        self.assertEqual(len(c.warnings), 1)
        r = c.hooks().set_settings("manual", False)
        self.assertTrue(r["ok"])
        self.assertTrue(r["warnings"])
        # A successful switch reconciles everything again: its warnings replace the old ones.
        self.assertEqual(c.hooks().get_settings()["warnings"], r["warnings"])
        self.assertEqual(c.warnings, r["warnings"])

    def test_switch_success_without_warnings_clears_old_warnings(self):
        c = self.ctl("tray", backend=FakeBackend(task="old", fail={"delete_task"}))
        c.startup(False)
        self.assertEqual(len(c.warnings), 1)
        c.backend.fail.clear()
        r = c.hooks().set_settings("manual", False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["warnings"], [])
        self.assertEqual(c.hooks().get_settings()["warnings"], [])

    def test_switch_failure_keeps_old_warnings(self):
        c = self.ctl("tray", backend=FakeBackend(task="old", fail={"delete_task"}))
        c.startup(False)
        before = list(c.warnings)
        c.backend.fail.add("create_task")
        r = c.hooks().set_settings("scheduler", False)
        self.assertFalse(r["ok"])
        self.assertEqual(c.hooks().get_settings()["warnings"], before)

    def test_set_settings_after_shutdown_does_nothing(self):
        c = self.ctl("tray")
        c.startup(False)
        c.shutdown()
        calls_before = list(self.loop.calls)
        r = c.hooks().set_settings("scheduler", False)
        self.assertEqual(r, {"ok": False, "error": "設定を変えられませんでした: 終了中です", "warnings": []})
        self.assertEqual(self.store.load().mode, "tray")
        self.assertEqual(self.loop.calls, calls_before)
        self.assertEqual(len(self.trays), 1)

    def test_apply_runtime_after_shutdown_does_nothing(self):
        c = self.ctl("scheduler")
        c.startup(False)
        c.shutdown()
        calls_before = list(self.loop.calls)
        c._apply_runtime("tray")
        self.assertEqual(self.trays, [])
        self.assertEqual(self.loop.calls, calls_before)

    def test_get_settings_and_fetch_mode(self):
        c = self.ctl("manual", autostart=True)
        h = c.hooks()
        s = h.get_settings()
        self.assertEqual((s["mode"], s["autostart"]), ("manual", True))
        self.assertEqual(s["data_dir"], str(self.paths.data_dir))
        self.assertEqual(h.fetch_mode(), "manual")
        h.open_data_dir()
        self.assertEqual(self.opened, [self.paths.data_dir])


class CloseTests(Base):
    def test_on_closing_tray_hides_and_cancels(self):
        c = self.ctl("tray")
        self.assertTrue(c.on_closing())
        self.assertEqual(c.window.calls, ["hide"])

    def test_on_closing_after_quit_allows(self):
        c = self.ctl("tray")
        w = c.window
        c.quit()
        self.assertFalse(c.on_closing())
        self.assertEqual(w.calls, ["destroy"])

    def test_on_closing_manual_allows(self):
        c = self.ctl("manual")
        self.assertFalse(c.on_closing())

    def test_shutdown_removes_app_json(self):
        c = self.ctl("tray")
        c.startup(False)
        write_app_json(self.paths.app_json, 1234, 5)
        c.shutdown()
        self.assertFalse(self.paths.app_json.exists())
        self.assertFalse(self.loop.running)
        self.assertTrue(self.trays[0].stopped)
        c.shutdown()  # missing app.json is fine

    def test_quit_and_show_before_window(self):
        c = self.ctl("tray")
        c.window = None
        c.hooks().show()
        c.quit()
        self.assertTrue(c.quitting)


class AppJsonTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.path = Path(self._td.name) / "app.json"

    def test_roundtrip(self):
        write_app_json(self.path, 8080, 42)
        self.assertEqual(read_app_json(self.path), {"port": 8080, "pid": 42})

    def test_read_broken(self):
        self.path.write_text("{oops", encoding="utf-8")
        self.assertIsNone(read_app_json(self.path))
        self.path.write_text(json.dumps([1]), encoding="utf-8")
        self.assertIsNone(read_app_json(self.path))
        self.path.write_text(json.dumps({"port": "x"}), encoding="utf-8")
        self.assertIsNone(read_app_json(self.path))

    def test_notify_existing_missing_file(self):
        self.assertFalse(notify_existing(self.path, lambda p: True))

    def test_notify_existing_stale_file(self):
        write_app_json(self.path, 8080, 42)
        self.assertFalse(notify_existing(self.path, lambda p: False))

    def test_notify_existing_ok(self):
        write_app_json(self.path, 8080, 42)
        seen = []
        self.assertTrue(notify_existing(self.path, lambda p: seen.append(p) or True))
        self.assertEqual(seen, [8080])

    def test_notify_existing_post_raises(self):
        write_app_json(self.path, 8080, 42)

        def boom(p):
            raise OSError("refused")
        self.assertFalse(notify_existing(self.path, boom))


class LaunchedFromTempTests(unittest.TestCase):
    def test_launched_from_temp(self):
        env = {"TEMP": r"C:\Users\a\AppData\Local\Temp"}
        self.assertTrue(launched_from_temp(r"C:\Users\a\AppData\Local\Temp\Rar$EX01\ROMarketTracker.exe", env))
        self.assertFalse(launched_from_temp(r"C:\Users\a\Downloads\ROMarketTracker\ROMarketTracker.exe", env))
        self.assertFalse(launched_from_temp(r"C:\Users\a\AppData\Local\Temporary\x.exe", env))
        self.assertFalse(launched_from_temp(r"C:\x\ROMarketTracker.exe", {}))

    def test_short_names_resolved_by_longpath(self):
        env = {"TEMP": r"C:\Users\TARO~1\AppData\Local\Temp"}
        lp = lambda p: p.replace("TARO~1", "taro")
        exe = r"C:\Users\taro\AppData\Local\Temp\x\ROMarketTracker.exe"
        self.assertTrue(launched_from_temp(exe, env, lp))
        self.assertFalse(launched_from_temp(exe, env))

    def test_tmp_and_slash_and_case(self):
        env = {"TMP": "c:/users/A/appdata/local/temp/"}
        self.assertTrue(launched_from_temp(r"C:\Users\a\AppData\Local\Temp\x.exe", env))


if __name__ == "__main__":
    unittest.main()
