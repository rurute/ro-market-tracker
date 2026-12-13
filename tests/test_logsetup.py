import builtins
import importlib
import logging
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from rotracker.logsetup import capture_app_logs, setup_logging


class LogSetupTest(unittest.TestCase):
    def setUp(self):
        self._hooks = (sys.excepthook, threading.excepthook)

    def tearDown(self):
        sys.excepthook, threading.excepthook = self._hooks
        for name in ("pywebview", "pystray"):
            lg = logging.getLogger(name)
            for h in list(lg.handlers):
                lg.removeHandler(h)
            lg.propagate = True
            lg.setLevel(logging.NOTSET)
        root = logging.getLogger("rotracker")
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()

    def _setup_captured(self, d):
        with mock.patch("sys.stderr", None):  # keep test output clean
            setup_logging(Path(d), lambda: "2026-12-13")
        capture_app_logs()

    def _log_text(self, d):
        for h in logging.getLogger("rotracker").handlers:
            h.flush()
        return (Path(d) / "2026-12-13.log").read_text(encoding="utf-8")

    def test_capture_app_logs_routes_library_loggers_to_file(self):
        with tempfile.TemporaryDirectory() as d:
            self._setup_captured(d)
            logging.getLogger("pywebview").warning("wv warn")
            logging.getLogger("pywebview").info("wv info")
            logging.getLogger("pystray._base").error("tray err")
            logging.getLogger("rotracker").info("own line")
            text = self._log_text(d)
            self.assertIn("WARNING [pywebview] wv warn", text)
            self.assertIn("INFO [pywebview] wv info", text)
            self.assertIn("ERROR [pystray._base] tray err", text)
            self.assertIn("INFO own line", text)  # rotracker's own lines keep their format
            self.assertNotIn("[rotracker]", text)
            # pywebview skips its own stderr handler when its logger already has handlers
            self.assertTrue(logging.getLogger("pywebview").handlers)
            self.assertFalse(logging.getLogger("pywebview").propagate)

    def test_capture_app_logs_logs_uncaught_thread_exceptions(self):
        with tempfile.TemporaryDirectory() as d:
            self._setup_captured(d)

            def boom():
                raise RuntimeError("thread boom")

            t = threading.Thread(target=boom, name="worker-x")
            t.start()
            t.join()
            text = self._log_text(d)
            self.assertIn("uncaught exception in thread worker-x", text)
            self.assertIn("RuntimeError: thread boom", text)

    def test_capture_app_logs_logs_uncaught_main_exceptions(self):
        with tempfile.TemporaryDirectory() as d:
            self._setup_captured(d)
            try:
                raise ValueError("main boom")
            except ValueError:
                sys.excepthook(*sys.exc_info())
            text = self._log_text(d)
            self.assertIn("uncaught exception", text)
            self.assertIn("ValueError: main boom", text)

    def test_daily_handler_rolls_over(self):
        with tempfile.TemporaryDirectory() as d:
            day = ["2026-12-13"]
            setup_logging(Path(d), lambda: day[0])
            log = logging.getLogger("rotracker")
            log.info("first")
            day[0] = "2026-12-14"
            log.info("second")
            for h in list(log.handlers):
                h.flush()
            a = (Path(d) / "2026-12-13.log").read_text(encoding="utf-8")
            b = (Path(d) / "2026-12-14.log").read_text(encoding="utf-8")
            self.assertEqual(len(a.splitlines()), 1)
            self.assertIn("first", a)
            self.assertEqual(len(b.splitlines()), 1)
            self.assertIn("second", b)

    def test_no_stream_handler_without_stderr(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("sys.stderr", None):
                setup_logging(Path(d), lambda: "2026-12-13")
            self.assertEqual(len(logging.getLogger("rotracker").handlers), 1)

    def test_config_module_does_not_import_yaml(self):
        real_import = builtins.__import__

        def fake(name, *a, **k):
            if name == "yaml" or name.startswith("yaml."):
                raise ImportError("no yaml")
            return real_import(name, *a, **k)

        with mock.patch.dict(sys.modules):
            sys.modules.pop("yaml", None)
            sys.modules.pop("rotracker.config", None)
            with mock.patch("builtins.__import__", fake):
                importlib.import_module("rotracker.config")


if __name__ == "__main__":
    unittest.main()
