import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rotracker.appcore import (
    AppController, launched_from_temp, notify_existing, read_app_json, write_app_json,
)
from rotracker.mutexes import FETCH, FakeMutexes
from rotracker.paths import AppPaths
from rotracker.registrations import FakeBackend
from rotracker.settings import Settings, SettingsStore
from rotracker.updater import MSG_BUSY, MSG_LAUNCH_FAILED, setup_args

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


SETUP = Path("updates") / "ROMarketTracker-setup-9.9.9.exe"
LOG = Path("logs") / "setup-9.9.9.log"


class FakeUpdater:
    def __init__(self, prepare=SETUP, allowed=True, release_url="https://example.com/r"):
        self.calls = []
        self.prepare = prepare
        self.allowed = allowed
        self.allow_http = False
        self.release_url = release_url
        self.record_error = None

    def startup(self):
        self.calls.append("startup")

    def check(self, manual):
        self.calls.append(("check", manual))

    def mark_checking(self):
        self.calls.append("mark_checking")

    def status(self):
        return {"available": True, "status": "ready", "release_url": self.release_url}

    def prepare_install(self):
        self.calls.append("prepare_install")
        return self.prepare

    def log_path(self):
        return LOG

    def record_attempt(self, log_file):
        self.calls.append("record_attempt")
        if self.record_error is not None:
            raise self.record_error

    def cancel_attempt(self):
        self.calls.append("cancel_attempt")

    def auto_install_allowed(self):
        return self.allowed


class UpdateBase(Base):
    def uctl(self, updater=None, present=None, mode="tray"):
        self.store.save(Settings(mode=mode, autostart=False))
        self.updater = updater or FakeUpdater()
        self.launch = mock.Mock()
        self.urls = []
        self.update_loops = []
        self.threads = []

        def make_update_loop(f):
            loop = FakeLoop()
            loop.run_once = f
            self.update_loops.append(loop)
            return loop

        def start_thread(f):
            self.threads.append(f)
            f()

        c = AppController(self.paths, self.store, FakeBackend(), EXE, self.loop, self.make_tray,
                          self.opened.append, updater=self.updater,
                          mutexes=FakeMutexes(present=present), launch=self.launch,
                          open_url=self.urls.append, make_update_loop=make_update_loop,
                          start_thread=start_thread)
        c.window = FakeWindow()
        return c


class InstallUpdateTests(UpdateBase):
    def test_install_update_launches_with_relaunch_then_quits(self):
        c = self.uctl()
        r = c.install_update()
        self.assertEqual(r, {"ok": True, "message": None})
        self.launch.assert_called_once_with(SETUP, setup_args(False, True, LOG))
        self.assertTrue(c.quitting)
        self.assertIn("destroy", c.window.calls)
        self.assertEqual(self.updater.calls[:2], ["prepare_install", "record_attempt"])

    def test_no_final_install_after_install_update(self):
        c = self.uctl()
        c.install_update()
        c.shutdown()
        c.final_install()
        self.assertEqual(self.launch.call_count, 1)

    def test_install_update_twice_launches_once(self):
        c = self.uctl()
        c.install_update()
        self.assertEqual(c.install_update(), {"ok": False, "message": None})
        self.assertEqual(self.launch.call_count, 1)

    def test_launch_error_cancels_attempt(self):
        c = self.uctl()
        self.launch.side_effect = OSError("denied")
        with self.assertLogs("rotracker", "WARNING"):
            c.install_update()
        self.assertIn("cancel_attempt", self.updater.calls)

    def test_install_update_refused_while_fetching(self):
        c = self.uctl(present={FETCH})
        self.assertEqual(c.install_update(), {"ok": False, "message": MSG_BUSY})
        self.launch.assert_not_called()
        self.assertNotIn("record_attempt", self.updater.calls)
        self.assertFalse(c.quitting)

    def test_install_update_launch_error_keeps_running(self):
        c = self.uctl()
        self.launch.side_effect = OSError("denied")
        with self.assertLogs("rotracker", "WARNING"):
            r = c.install_update()
        self.assertEqual(r, {"ok": False, "message": MSG_LAUNCH_FAILED.format("denied")})
        self.assertFalse(c.quitting)
        self.assertNotIn("destroy", c.window.calls)
        # Not marked as launched: the user may try again.
        self.launch.side_effect = None
        self.assertTrue(c.install_update()["ok"])

    def test_install_update_prepare_failure(self):
        c = self.uctl(updater=FakeUpdater(prepare="消えました"))
        self.assertEqual(c.install_update(), {"ok": False, "message": "消えました"})
        self.launch.assert_not_called()
        self.assertNotIn("record_attempt", self.updater.calls)

    def test_install_update_recheck_failure_starts_a_check(self):
        c = self.uctl(updater=FakeUpdater(prepare="消えました"))
        self.assertEqual(c.install_update(), {"ok": False, "message": "消えました"})
        self.assertEqual(len(self.threads), 1)
        self.assertIn(("check", True), self.updater.calls)
        self.launch.assert_not_called()

    def test_install_update_refused_after_shutdown(self):
        c = self.uctl()
        c.shutdown()
        self.assertEqual(c.install_update(), {"ok": False, "message": None})
        self.launch.assert_not_called()
        self.assertNotIn("prepare_install", self.updater.calls)

    def test_install_update_refused_on_system_exit(self):
        c = self.uctl()
        c.system_exit = True
        self.assertEqual(c.install_update(), {"ok": False, "message": None})
        self.launch.assert_not_called()
        self.assertNotIn("prepare_install", self.updater.calls)

    def test_install_update_record_error_does_not_launch(self):
        u = FakeUpdater()
        u.record_error = OSError("disk full")
        c = self.uctl(updater=u)
        with self.assertLogs("rotracker", "WARNING"):
            r = c.install_update()
        self.assertEqual(r, {"ok": False, "message": MSG_LAUNCH_FAILED.format("disk full")})
        self.launch.assert_not_called()
        self.assertFalse(c.quitting)

    def test_install_update_without_updater(self):
        c = self.ctl()
        self.assertEqual(c.install_update(), {"ok": False, "message": None})
        c.check_update()
        c.final_install()
        h = c.hooks()
        self.assertIsNone(h.update_status)
        self.assertIsNone(h.update_check)
        self.assertIsNone(h.update_install)
        self.assertIsNone(h.open_url)

    def test_open_about_without_updater(self):
        c = self.ctl()
        urls = []
        c.open_url = urls.append
        self.assertTrue(c.hooks().open_about("https://example.com/a"))
        self.assertEqual(urls, ["https://example.com/a"])

    def test_open_about_error_is_false(self):
        c = self.ctl()
        c.open_url = mock.Mock(side_effect=OSError("no handler"))
        with self.assertLogs("rotracker", "WARNING"):
            self.assertFalse(c.hooks().open_about("https://example.com/a"))

    def test_open_about_without_opener(self):
        self.assertFalse(self.ctl().hooks().open_about("https://example.com/a"))


class FinalInstallTests(UpdateBase):
    def test_final_install_on_user_quit(self):
        c = self.uctl()
        c.shutdown()
        c.final_install()
        self.launch.assert_called_once_with(SETUP, setup_args(True, False, LOG))
        self.assertEqual(self.updater.calls, ["prepare_install", "record_attempt"])

    def test_final_install_runs_once(self):
        c = self.uctl()
        c.final_install()
        c.final_install()
        self.assertEqual(self.launch.call_count, 1)

    def test_no_install_on_system_exit(self):
        c = self.uctl()
        c.system_exit = True
        c.final_install()
        self.launch.assert_not_called()
        self.assertNotIn("record_attempt", self.updater.calls)

    def test_no_final_install_after_three_failures(self):
        c = self.uctl(updater=FakeUpdater(allowed=False))
        c.final_install()
        self.launch.assert_not_called()
        self.assertNotIn("prepare_install", self.updater.calls)

    def test_no_final_install_while_fetching(self):
        c = self.uctl(present={FETCH})
        c.final_install()
        self.launch.assert_not_called()
        self.assertNotIn("record_attempt", self.updater.calls)

    def test_final_install_prepare_failure_does_not_launch(self):
        c = self.uctl(updater=FakeUpdater(prepare="消えました"))
        c.final_install()
        self.launch.assert_not_called()

    def test_final_install_launch_error_is_logged_only(self):
        c = self.uctl()
        self.launch.side_effect = OSError("denied")
        with self.assertLogs("rotracker", "WARNING"):
            c.final_install()
        self.assertEqual(self.updater.calls[-1], "cancel_attempt")

    def test_final_install_never_raises(self):
        u = FakeUpdater()
        u.record_error = RuntimeError("no release is known")
        c = self.uctl(updater=u)
        with self.assertLogs("rotracker", "WARNING"):
            c.final_install()
        self.launch.assert_not_called()


class UpdateCheckTests(UpdateBase):
    def test_check_update_marks_checking_before_thread(self):
        c = self.uctl()
        c.check_update()
        self.assertEqual(self.updater.calls, ["mark_checking", ("check", True)])
        self.assertEqual(len(self.threads), 1)

    def test_update_loop_started_and_stopped(self):
        c = self.uctl(mode="scheduler")
        c.startup(False)
        self.assertEqual(self.updater.calls, ["startup"])
        self.assertEqual(len(self.update_loops), 1)
        loop = self.update_loops[0]
        self.assertIsNot(loop, self.loop)
        self.assertTrue(loop.running)
        loop.run_once()
        self.assertEqual(self.updater.calls[-1], ("check", False))
        c.shutdown()
        self.assertFalse(loop.running)
        self.assertEqual(loop.calls, ["start", "stop"])

    def test_update_hooks(self):
        c = self.uctl()
        h = c.hooks()
        self.assertEqual(h.update_status(), self.updater.status())
        h.update_check()
        self.assertIn(("check", True), self.updater.calls)
        self.assertTrue(h.update_install()["ok"])

    def test_open_url_opens_https(self):
        c = self.uctl()
        self.assertTrue(c.hooks().open_url("https://example.com/r"))
        self.assertEqual(self.urls, ["https://example.com/r"])

    def test_open_url_rejects_non_https(self):
        c = self.uctl()
        for url in ("http://example.com/r", "file:///C:/x.exe", "", None):
            self.assertFalse(c.hooks().open_url(url))
        self.assertEqual(self.urls, [])

    def test_open_url_http_allowed_with_override(self):
        c = self.uctl()
        self.updater.allow_http = True
        self.assertTrue(c.hooks().open_url("http://127.0.0.1/r"))

    def test_open_url_error_is_false(self):
        c = self.uctl()

        def boom(url):
            raise OSError("no handler")

        c.open_url = boom
        with self.assertLogs("rotracker", "WARNING"):
            self.assertFalse(c.hooks().open_url("https://example.com/r"))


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
