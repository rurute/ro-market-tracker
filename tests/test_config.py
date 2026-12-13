import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from rotracker.config import ConfigError, ItemConfig, load_config
from tests.helpers import close_rotracker_logging


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        close_rotracker_logging()
        self._tmp.cleanup()

    def write(self, text: str) -> Path:
        p = self.tmp / "config.yaml"
        p.write_text(text, encoding="utf-8")
        return p

    def test_loads_items(self):
        p = self.write("items:\n  - id: 25865\n    memo: 時間の宝石\n  - id: 470469\n")
        self.assertEqual(
            load_config(p),
            [ItemConfig(25865, "時間の宝石"), ItemConfig(470469, None)],
        )

    def test_missing_file(self):
        p = self.tmp / "nope.yaml"
        with self.assertRaises(ConfigError) as cm:
            load_config(p)
        self.assertIn(str(p), str(cm.exception))

    def test_no_items(self):
        for text in ("{}\n", "items: []\n"):
            with self.subTest(text=text):
                with self.assertRaises(ConfigError):
                    load_config(self.write(text))

    def test_id_must_be_int(self):
        for entry in ('id: "25865"', "id: true", "id: 0", "memo: x"):
            with self.subTest(entry=entry):
                with self.assertRaises(ConfigError):
                    load_config(self.write(f"items:\n  - {entry}\n"))

    def test_duplicate_id(self):
        p = self.write("items:\n  - id: 25865\n  - id: 25865\n")
        with self.assertRaises(ConfigError) as cm:
            load_config(p)
        self.assertIn("25865", str(cm.exception))

    def test_yaml_syntax_error_is_one_line(self):
        p = self.write("items:\n  - id: 1\n  - [unclosed\n")
        with self.assertRaises(ConfigError) as cm:
            load_config(p)
        self.assertNotIn("\n", str(cm.exception))
        self.assertIn("line", str(cm.exception))

    @staticmethod
    def no_network(url):
        raise AssertionError(f"unexpected request: {url}")

    def test_cli_config_error_logged(self):
        from rotracker.cli import main

        p = self.write("items: []\n")
        logs = self.tmp / "logs"
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["fetch", "--config", str(p), "--db", str(self.tmp / "market.db"),
                                   "--log-dir", str(logs)], _get=self.no_network), 2)
        text = "".join(f.read_text(encoding="utf-8") for f in logs.glob("*.log"))
        self.assertIn("config error", text)

    def test_cli_config_error_exit_2(self):
        from rotracker.cli import main

        p = self.write("items: []\n")
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["fetch", "--config", str(p), "--db", str(self.tmp / "market.db"),
                         "--log-dir", str(self.tmp / "logs")], _get=self.no_network)
        self.assertEqual(code, 2)
        self.assertIn("config error:", err.getvalue())


if __name__ == "__main__":
    unittest.main()
