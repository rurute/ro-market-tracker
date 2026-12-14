import io
import logging
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from rotracker import cli
from rotracker.db import connect
from rotracker.mutexes import FETCH, SETUP, FakeMutexes
from rotracker.paths import AppPaths
from rotracker.registrations import FakeBackend
from tests.helpers import FixtureGet

T0 = "2026-12-13T12:00:00"
APP_ONLY_MESSAGE = "アプリはビルドした .exe でだけ動きます。開発では serve を使ってください"


class CliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def frozen(self):
        """Pretend to be the built .exe with LOCALAPPDATA pointing into the temp dir."""
        for p in (
            mock.patch("sys.frozen", True, create=True),
            mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp)}),
        ):
            p.start()
            self.addCleanup(p.stop)

    def fake_app(self, code=0):
        run = mock.Mock(return_value=code)
        module = mock.Mock(run=run)
        setup = mock.patch("rotracker.cli.setup_logging")
        modules = mock.patch.dict(sys.modules, {"rotracker.app": module})
        self.setup_logging = setup.start()
        self.addCleanup(setup.stop)
        modules.start()
        self.addCleanup(modules.stop)
        return run

    def expected_paths(self):
        base = self.tmp / "ROMarketTracker"
        return AppPaths(
            data_dir=base,
            db=base / "market.db",
            log_dir=base / "logs",
            settings=base / "settings.json",
            app_json=base / "app.json",
        )

    def test_no_args_not_frozen_returns_2(self):
        run = self.fake_app()
        err = io.StringIO()
        with mock.patch("sys.frozen", False, create=True), redirect_stderr(err):
            self.assertEqual(cli.main([]), 2)
        self.assertIn(APP_ONLY_MESSAGE, err.getvalue())
        run.assert_not_called()
        self.setup_logging.assert_not_called()

    def test_no_args_frozen_calls_app_run(self):
        self.frozen()
        run = self.fake_app(code=0)
        self.assertEqual(cli.main([]), 0)
        run.assert_called_once_with(False, self.expected_paths())
        self.setup_logging.assert_called_once()
        self.assertEqual(self.setup_logging.call_args.args[0], self.expected_paths().log_dir)

    def test_minimized_flag_passed(self):
        self.frozen()
        run = self.fake_app(code=1)
        self.assertEqual(cli.main(["--minimized"]), 1)
        run.assert_called_once_with(True, self.expected_paths())

    def test_frozen_fetch_skips_config(self):
        self.frozen()
        work = self.tmp / "cwd"
        work.mkdir()
        (work / "config.yaml").write_text("items: [: broken\n", encoding="utf-8")
        old_cwd = os.getcwd()
        os.chdir(work)
        self.addCleanup(os.chdir, old_cwd)
        root = logging.getLogger("rotracker")
        saved = (list(root.handlers), root.level, root.propagate)

        def restore_logger():
            for h in list(root.handlers):
                root.removeHandler(h)
                h.close()
            handlers, level, propagate = saved
            for h in handlers:
                root.addHandler(h)
            root.setLevel(level)
            root.propagate = propagate

        self.addCleanup(restore_logger)
        db = self.tmp / "db" / "market.db"
        logs = self.tmp / "logs"
        with redirect_stderr(io.StringIO()):
            code = cli.main(["fetch", "--db", str(db), "--log-dir", str(logs)],
                            _get=FixtureGet(), _sleep=lambda s: None, _now=lambda: T0,
                            _slot_kwargs={"gap": 0, "poll": 0.001})
        self.assertNotEqual(code, 2)
        conn = connect(db)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 0)
        finally:
            conn.close()

    def test_frozen_defaults_from_localappdata(self):
        self.frozen()
        paths = self.expected_paths()
        for command in ("fetch", "serve"):
            args = cli._parser().parse_args([command])
            self.assertEqual(args.db, paths.db, command)
            self.assertEqual(args.log_dir, paths.log_dir, command)

    def test_dev_defaults_unchanged(self):
        with mock.patch("sys.frozen", False, create=True):
            for command in ("fetch", "serve"):
                args = cli._parser().parse_args([command])
                self.assertEqual(args.db, Path("data/market.db"), command)
                self.assertEqual(args.log_dir, Path("logs"), command)
                self.assertEqual(args.config, Path("config.yaml"), command)


    def test_frozen_fetch_exits_0_when_setup_running(self):
        self.frozen()
        m = FakeMutexes(present={SETUP})
        with mock.patch("rotracker.cli.setup_logging"), mock.patch("rotracker.cli.run_job_logged") as run_job:
            self.assertEqual(cli.main(["fetch"], _mutexes=m, _get=FixtureGet()), 0)
        run_job.assert_not_called()
        self.assertEqual(m.released, [FETCH])

    def test_frozen_fetch_holds_fetch_mutex_until_done(self):
        self.frozen()
        m = FakeMutexes()
        seen = []

        def job(*a, **k):
            seen.append((list(m.held), list(m.released)))
            return 0

        with mock.patch("rotracker.cli.setup_logging"), mock.patch("rotracker.cli.run_job_logged", side_effect=job):
            self.assertEqual(cli.main(["fetch"], _mutexes=m, _get=FixtureGet()), 0)
        self.assertEqual(seen, [([FETCH], [])])
        self.assertEqual(m.released, [FETCH])

    def test_frozen_fetch_releases_mutex_when_job_raises(self):
        self.frozen()
        m = FakeMutexes()
        with mock.patch("rotracker.cli.setup_logging"), mock.patch(
            "rotracker.cli.run_job_logged", side_effect=RuntimeError("boom")
        ):
            with self.assertRaises(RuntimeError):
                cli.main(["fetch"], _mutexes=m, _get=FixtureGet())
        self.assertEqual(m.released, [FETCH])

    def test_dev_fetch_takes_no_mutex(self):
        m = FakeMutexes()
        db = self.tmp / "m.db"
        cfg = self.tmp / "config.yaml"
        cfg.write_text("items: []\n", encoding="utf-8")
        with mock.patch("sys.frozen", False, create=True), mock.patch("rotracker.cli.setup_logging"), \
                mock.patch("rotracker.cli.run_job_logged", return_value=0):
            cli.main(["fetch", "--db", str(db), "--config", str(cfg), "--log-dir", str(self.tmp)],
                     _mutexes=m, _get=FixtureGet())
        self.assertEqual(m.calls, [])

    def test_unregister_deletes_task_and_run(self):
        self.frozen()
        b = FakeBackend(task=r'"C:\x\ROMarketTracker.exe"', run=r'"C:\x\ROMarketTracker.exe" --minimized')
        with mock.patch("rotracker.cli.setup_logging"):
            self.assertEqual(cli.main(["unregister"], _backend=b), 0)
        self.assertIsNone(b.task_command())
        self.assertIsNone(b.run_value())

    def test_unregister_nothing_registered_returns_0(self):
        self.frozen()
        b = FakeBackend()
        with mock.patch("rotracker.cli.setup_logging"):
            self.assertEqual(cli.main(["unregister"], _backend=b), 0)

    def test_unregister_failure_returns_1_and_tries_both(self):
        self.frozen()
        b = FakeBackend(task="x", run="y", fail={"delete_task"})
        with mock.patch("rotracker.cli.setup_logging"):
            self.assertEqual(cli.main(["unregister"], _backend=b), 1)
        self.assertIsNone(b.run_value())  # run still deleted

    def test_unregister_not_frozen_returns_2(self):
        b = FakeBackend(task="x", run="y")
        err = io.StringIO()
        with mock.patch("sys.frozen", False, create=True), redirect_stderr(err):
            self.assertEqual(cli.main(["unregister"], _backend=b), 2)
        self.assertIn(APP_ONLY_MESSAGE, err.getvalue())
        self.assertEqual(b.calls, [])

    def test_unregister_does_not_touch_settings(self):
        self.frozen()
        settings = self.expected_paths().settings
        settings.parent.mkdir(parents=True)
        settings.write_text('{"mode": "scheduler"}', encoding="utf-8")
        before = settings.read_bytes()
        b = FakeBackend(task="x", run="y")
        with mock.patch("rotracker.cli.setup_logging"):
            cli.main(["unregister"], _backend=b)
        self.assertEqual(settings.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
