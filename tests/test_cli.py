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
from rotracker.paths import AppPaths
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


if __name__ == "__main__":
    unittest.main()
