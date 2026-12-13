import builtins
import importlib
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rotracker.logsetup import setup_logging


class LogSetupTest(unittest.TestCase):
    def tearDown(self):
        root = logging.getLogger("rotracker")
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()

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
