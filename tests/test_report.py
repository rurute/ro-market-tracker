import json
import re
import tempfile
import unittest
from pathlib import Path

from rotracker.db import RunRecord, connect, insert_trades, record_run
from rotracker.normalize import assign_trade_keys, normalize_trade
from rotracker.report import build_report_data, render_report, write_report

FIXTURES = Path(__file__).parent / "fixtures"
NOW = "2026-12-13T12:00:00"


def rows(item_id):
    return json.loads((FIXTURES / f"item_{item_id}.json").read_text(encoding="utf-8"))


def load_items(conn, *item_ids):
    for item_id in item_ids:
        insert_trades(conn, assign_trade_keys([normalize_trade(r, item_id) for r in rows(item_id)]), NOW)


def run(at, item_id, status="ok", gap="none", error=None):
    return RunRecord(at, item_id, status, 1000, 0, 0, gap, error)


class ReportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.conn = connect(self.tmp / "market.db")

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def item(self, data, item_id):
        return next(i for i in data["items"] if i["item_id"] == item_id)

    def test_build_data_from_fixtures(self):
        load_items(self.conn, 25865, 470469)
        record_run(self.conn, run("2026-12-13T09:00:00", 25865, gap="possible_gap"))
        record_run(self.conn, run("2026-12-13T11:00:00", 25865))
        data = build_report_data(self.conn, NOW)
        self.assertEqual(data["generated_at"], NOW)
        self.assertEqual([i["item_id"] for i in data["items"]], [25865, 470469])
        gem = self.item(data, 25865)
        self.assertEqual(gem["name"], "時間の宝石")
        self.assertEqual(len(gem["trades"]), 1000)
        dates = [t[0] for t in gem["trades"]]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(gem["trades"][-1], ["2026-12-13T10:55:39", 630000.0, 20, 0, 0, 0, 0, None, "none"])
        self.assertEqual(gem["last_status"], "ok")
        self.assertEqual(gem["last_success_at"], "2026-12-13T11:00:00")
        self.assertEqual([p["kind"] for p in gem["problems"]], ["possible_gap"])
        self.assertEqual(len(self.item(data, 470469)["trades"]), 1000)

    def test_trade_tuple_has_adjusted_price(self):
        load_items(self.conn, 470469)
        self.conn.execute("UPDATE trades SET card_status = 'ok', adjusted_unit_price = 800.0 WHERE card1 = 'トリスカード'")
        self.conn.commit()
        trades = self.item(build_report_data(self.conn, NOW), 470469)["trades"]
        row = next(t for t in trades if t[8] == "ok")
        self.assertEqual((row[4], row[7]), (1, 800.0))

    def test_item_with_runs_but_no_trades(self):
        record_run(self.conn, run("2026-12-13T11:00:00", 999, status="error", error="boom"))
        item = self.item(build_report_data(self.conn, NOW), 999)
        self.assertEqual(item["name"], "ID 999")
        self.assertEqual(item["trades"], [])
        self.assertIsNone(item["last_success_at"])
        self.assertEqual(item["last_status"], "error")
        self.assertEqual(item["problems"], [{"at": "2026-12-13T11:00:00", "kind": "error", "detail": "boom"}])

    def test_problems_window_7_days(self):
        record_run(self.conn, run("2026-12-05T12:00:00", 1, status="error", error="old"))
        record_run(self.conn, run("2026-12-07T12:00:00", 1, status="error", error="recent"))
        problems = self.item(build_report_data(self.conn, NOW), 1)["problems"]
        self.assertEqual([p["detail"] for p in problems], ["recent"])

    def test_render_escapes_script_close(self):
        raw = dict(rows(25865)[0], item_name="悪い</script><b>名前")
        insert_trades(self.conn, assign_trade_keys([normalize_trade(raw, 1)]), NOW)
        html = render_report(build_report_data(self.conn, NOW))
        m = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(m)
        data = json.loads(m.group(1))
        self.assertEqual(data["items"][0]["name"], "悪い</script><b>名前")
        self.assertIn("https://cdn.jsdelivr.net/npm/chart.js@4", html)

    def test_render_payload_has_no_raw_angle_brackets(self):
        raw = dict(rows(25865)[0], item_name="<!--<script>x")
        insert_trades(self.conn, assign_trade_keys([normalize_trade(raw, 1)]), NOW)
        record_run(self.conn, run(NOW, 1, status="error", error="response is not JSON: '<!--[if IE]><script'"))
        html = render_report(build_report_data(self.conn, NOW))
        m = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
        payload = m.group(1)
        self.assertNotIn("<", payload)
        data = json.loads(payload)
        self.assertEqual(data["items"][0]["name"], "<!--<script>x")
        self.assertIn("<script", data["items"][0]["problems"][0]["detail"])

    def test_write_report_atomic(self):
        load_items(self.conn, 25865)
        out = self.tmp / "out" / "report.html"
        write_report(self.conn, out, NOW)
        self.assertTrue(out.exists())
        self.assertEqual([p.name for p in out.parent.iterdir()], ["report.html"])

    def test_only_configured_items_in_config_order(self):
        load_items(self.conn, 25865, 470469)
        data = build_report_data(self.conn, NOW, item_ids=[470469, 999])
        self.assertEqual([i["item_id"] for i in data["items"]], [470469, 999])
        self.assertEqual(self.item(data, 999)["name"], "ID 999")

    def test_cli_report_hides_items_not_in_config(self):
        from rotracker.cli import main

        load_items(self.conn, 25865, 470469)
        cfg = self.tmp / "only.yaml"
        cfg.write_text("items:\n  - id: 470469\n", encoding="utf-8")
        out = self.tmp / "only" / "report.html"
        db_path = self.conn.execute("PRAGMA database_list").fetchone()[2]
        self.assertEqual(main(["report", "--config", str(cfg), "--db", db_path, "--out", str(out),
                               "--log-dir", str(self.tmp / "logs")]), 0)
        html = out.read_text(encoding="utf-8")
        self.assertIn("レイディアントアビスグリーブ", html)
        self.assertNotIn("時間の宝石", html)

    def test_cli_report_with_broken_config_shows_all(self):
        from rotracker.cli import main

        load_items(self.conn, 25865)
        cfg = self.tmp / "bad.yaml"
        cfg.write_text("items: [\n", encoding="utf-8")
        out = self.tmp / "bad" / "report.html"
        db_path = self.conn.execute("PRAGMA database_list").fetchone()[2]
        self.assertEqual(main(["report", "--config", str(cfg), "--db", db_path, "--out", str(out),
                               "--log-dir", str(self.tmp / "logs")]), 0)
        self.assertIn("時間の宝石", out.read_text(encoding="utf-8"))

    def test_cli_report_and_fetch_writes_report(self):
        from rotracker.cli import main
        from tests.test_fetch import FixtureGet

        cfg = self.tmp / "config.yaml"
        cfg.write_text("items:\n  - id: 25865\n", encoding="utf-8")
        common = ["--config", str(cfg), "--db", str(self.tmp / "cli.db"),
                  "--log-dir", str(self.tmp / "logs")]
        out1 = self.tmp / "o1" / "report.html"
        self.assertEqual(main(["report", *common, "--out", str(out1)]), 0)
        self.assertTrue(out1.exists())
        out2 = self.tmp / "o2" / "report.html"
        main(["fetch", *common, "--out", str(out2)], _get=FixtureGet(), _sleep=lambda s: None)
        self.assertTrue(out2.exists())
        out3 = self.tmp / "o3" / "report.html"
        code = main(["fetch", *common, "--out", str(out3)],
                    _get=FixtureGet({25865: b"<html>"}), _sleep=lambda s: None)
        self.assertEqual(code, 1)
        self.assertTrue(out3.exists())


if __name__ == "__main__":
    unittest.main()
