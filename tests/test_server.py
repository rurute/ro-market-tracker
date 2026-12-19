import http.client
import io
import json
import logging
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import rotracker
from rotracker.db import RunRecord, connect, record_run
from rotracker.items import add_item, get_item
from rotracker.server import AppHooks, make_server
from rotracker.slot import RequestSlot
from tests.helpers import FixtureGet

ITEM = 25865
OTHER = 470469
T0 = "2026-12-13T12:00:00"
FAST = dict(lease=1.0, renew_every=0.1, gap=0, poll=0.005)
TRACKER = {"X-RO-Tracker": "1"}


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class ServerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "market.db"
        self.get = FixtureGet()
        self.now = Clock()
        self.others = []
        # Expected fetch warnings stay out of the test output.
        self.quiet = logging.NullHandler()
        logging.getLogger("rotracker.fetch").addHandler(self.quiet)
        self.start()

    def start(self, **kw):
        kw.setdefault("screen_wait", 1.0)
        self.server = make_server(self.db, 0, get=self.get, sleep=lambda s: None, now=self.now,
                                  slot_kwargs=FAST, **kw)
        # Join request threads on server_close, so none still holds market.db when the temp
        # folder is deleted (Windows cannot delete an open file).
        self.server.daemon_threads = False
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for s in self.others:
            s.release(sent=False)
        logging.getLogger("rotracker.fetch").removeHandler(self.quiet)

    def request(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            h = dict(headers or {})
            data = raw
            if body is not None:
                data = json.dumps(body).encode()
                h.setdefault("Content-Type", "application/json")
            c.request(method, path, body=data, headers=h)
            r = c.getresponse()
            payload = r.read()
            return r, payload
        finally:
            c.close()

    def json(self, method, path, body=None, headers=None, raw=None):
        r, payload = self.request(method, path, body, headers, raw)
        return r.status, json.loads(payload)

    def post(self, path, body=None, raw=None):
        return self.json("POST", path, body if body is not None or raw is not None else {},
                         headers=TRACKER, raw=raw)

    def db_conn(self):
        c = connect(self.db)
        self.addCleanup(c.close)
        return c

    def hold_slot(self):
        other = RequestSlot(self.db, "other-holder", **FAST)
        self.assertTrue(other.acquire(1))
        self.others.append(other)

    def make_hooks(self, mode="tray", result=None):
        self.calls = []
        result = result if result is not None else {"ok": True, "error": None, "warnings": []}

        def set_settings(m, a):
            self.calls.append(("set", m, a))
            return result

        return AppHooks(
            fetch_mode=lambda: mode,
            get_settings=lambda: {"mode": mode, "autostart": False, "data_dir": "D", "warnings": []},
            set_settings=set_settings,
            show=lambda: self.calls.append("show"),
            open_data_dir=lambda: self.calls.append("open_dir"),
        )

    def restart(self, **kw):
        self.server.shutdown()
        self.server.server_close()
        self.start(**kw)

    # --- tests ---

    def test_chart_js_served(self):
        r, body = self.request("GET", "/assets/chart.umd.min.js")
        self.assertEqual((r.status, r.getheader("Content-Type")),
                         (200, "application/javascript; charset=utf-8"))
        self.assertEqual(body, (Path(rotracker.__file__).parent / "report_assets" / "chart.umd.min.js").read_bytes())

    def test_settings_unavailable_without_hooks(self):
        self.assertEqual(self.json("GET", "/api/settings", headers=TRACKER),
                         (200, {"available": False, "version": rotracker.__version__}))
        self.assertEqual(self.post("/api/settings", {"mode": "tray", "autostart": False})[0], 404)
        self.assertEqual(self.post("/api/app/show"), (200, {"available": False}))
        self.assertEqual(self.post("/api/app/open-data-dir"), (200, {"available": False}))

    def test_settings_requires_header(self):
        self.restart(hooks=self.make_hooks())
        self.assertEqual(self.json("GET", "/api/settings")[0], 403)
        for path in ("/api/settings", "/api/app/show", "/api/app/open-data-dir"):
            self.assertEqual(self.json("POST", path, {"mode": "tray", "autostart": False})[0], 403, path)
        self.assertEqual(self.calls, [])

    def test_settings_get_with_hooks(self):
        self.restart(hooks=self.make_hooks())
        self.assertEqual(self.json("GET", "/api/settings", headers=TRACKER),
                         (200, {"available": True, "version": rotracker.__version__, "mode": "tray",
                                "autostart": False, "data_dir": "D", "warnings": []}))

    def test_settings_post_calls_hook(self):
        self.restart(hooks=self.make_hooks())
        status, data = self.post("/api/settings", {"mode": "scheduler", "autostart": False})
        self.assertEqual((status, data), (200, {"ok": True, "error": None, "warnings": []}))
        self.assertEqual(self.calls, [("set", "scheduler", False)])

    def test_settings_post_bad_mode(self):
        self.restart(hooks=self.make_hooks())
        for body in ({"mode": "nope", "autostart": False}, {"mode": "tray", "autostart": "yes"},
                     {"mode": "tray", "autostart": 1}, {"mode": 1, "autostart": True}, {"mode": "tray"},
                     {"autostart": True}):
            self.assertEqual(self.post("/api/settings", body)[0], 400, body)
        self.assertEqual(self.post("/api/settings", raw=b"[1]")[0], 400)
        self.assertEqual(self.calls, [])

    def test_settings_post_failure_502(self):
        failure = {"ok": False, "error": "boom", "warnings": []}
        self.restart(hooks=self.make_hooks(result=failure))
        self.assertEqual(self.post("/api/settings", {"mode": "manual", "autostart": True}), (502, failure))

    def test_app_show_and_open_dir_call_hooks(self):
        self.restart(hooks=self.make_hooks())
        self.assertEqual(self.post("/api/app/show"), (200, {"available": True}))
        self.assertEqual(self.post("/api/app/open-data-dir"), (200, {"available": True}))
        self.assertEqual(self.calls, ["show", "open_dir"])

    def about_hooks(self, ok=True):
        hooks = self.make_hooks()
        hooks.open_about = lambda url: self.calls.append(("about", url)) or ok
        return hooks

    def test_open_about_opens_fixed_urls(self):
        self.restart(hooks=self.about_hooks())
        for target in ("github", "rotool"):
            self.assertEqual(self.post("/api/app/open-about", {"target": target}), (200, {"ok": True}))
        self.assertEqual(self.calls, [("about", "https://github.com/rurute/ro-market-tracker"),
                                      ("about", "https://rotool.gungho.jp/item/")])

    def test_open_about_bad_target(self):
        self.restart(hooks=self.about_hooks())
        for body in ({}, {"target": "https://example.com/"}, {"target": []}, {"target": None}, {"target": 1}):
            self.assertEqual(self.post("/api/app/open-about", body)[0], 400, body)
        self.assertEqual(self.calls, [])

    def test_open_about_requires_header(self):
        self.restart(hooks=self.about_hooks())
        self.assertEqual(self.json("POST", "/api/app/open-about", {"target": "github"})[0], 403)
        self.assertEqual(self.calls, [])

    def test_open_about_failure(self):
        self.restart(hooks=self.about_hooks(ok=False))
        self.assertEqual(self.post("/api/app/open-about", {"target": "github"}), (200, {"ok": False}))

    def test_open_about_without_hooks(self):
        self.assertEqual(self.post("/api/app/open-about", {"target": "github"})[0], 404)

    def update_hooks(self, install=None, status=None):
        hooks = self.make_hooks()
        self.ustatus = status if status is not None else {
            "available": True, "status": "notify", "current": rotracker.__version__, "latest": "9.9.9",
            "percent": None, "release_url": "https://example.com/r", "message": None}
        self.install_result = install if install is not None else {"ok": True, "message": None}
        hooks.update_status = lambda: dict(self.ustatus)

        def check():
            self.calls.append("check")
            self.ustatus["status"] = "checking"

        def do_install():
            self.calls.append("install")
            return self.install_result

        hooks.update_check = check
        hooks.update_install = do_install
        hooks.open_url = lambda url: self.calls.append(("open", url))
        return hooks

    def test_update_unavailable_without_hooks(self):
        self.assertEqual(self.json("GET", "/api/update", headers=TRACKER),
                         (200, {"available": False, "current": rotracker.__version__}))
        for path in ("/api/update/check", "/api/update/install", "/api/update/open-page"):
            self.assertEqual(self.post(path)[0], 404, path)

    def test_update_unavailable_with_hooks_but_no_updater(self):
        self.restart(hooks=self.make_hooks())
        self.assertEqual(self.json("GET", "/api/update", headers=TRACKER),
                         (200, {"available": False, "current": rotracker.__version__}))
        for path in ("/api/update/check", "/api/update/install", "/api/update/open-page"):
            self.assertEqual(self.post(path)[0], 404, path)
        self.assertEqual(self.calls, [])

    def test_update_status_passthrough(self):
        self.restart(hooks=self.update_hooks())
        self.assertEqual(self.json("GET", "/api/update", headers=TRACKER), (200, self.ustatus))

    def test_update_check_returns_status_after_check(self):
        self.restart(hooks=self.update_hooks())
        status, data = self.post("/api/update/check")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "checking")
        self.assertEqual(self.calls, ["check"])

    def test_update_requires_header(self):
        self.restart(hooks=self.update_hooks())
        self.assertEqual(self.json("GET", "/api/update")[0], 403)
        for path in ("/api/update/check", "/api/update/install", "/api/update/open-page"):
            self.assertEqual(self.json("POST", path, {})[0], 403, path)
        self.assertEqual(self.calls, [])

    def test_update_install_ok(self):
        self.restart(hooks=self.update_hooks())
        self.assertEqual(self.post("/api/update/install"), (200, {"ok": True, "message": None}))
        self.assertEqual(self.calls, ["install"])

    def test_update_install_conflict(self):
        failure = {"ok": False, "message": "取得の途中です。終わってから押してください"}
        self.restart(hooks=self.update_hooks(install=failure))
        self.assertEqual(self.post("/api/update/install"), (409, failure))

    def test_open_page_uses_status_url(self):
        self.restart(hooks=self.update_hooks())
        status, data = self.post("/api/update/open-page", {"url": "https://evil.example/x.exe"})
        self.assertEqual((status, data), (200, {"ok": True}))
        self.assertEqual(self.calls, [("open", "https://example.com/r")])

    def test_open_page_without_url(self):
        hooks = self.update_hooks()
        self.ustatus["release_url"] = None
        self.restart(hooks=hooks)
        self.assertEqual(self.post("/api/update/open-page"), (200, {"ok": False}))
        self.assertEqual(self.calls, [])

    def test_open_page_rejected_by_hook(self):
        hooks = self.update_hooks()
        hooks.open_url = lambda url: False
        self.restart(hooks=hooks)
        self.assertEqual(self.post("/api/update/open-page"), (200, {"ok": False}))

    def test_dashboard_passes_fetch_mode(self):
        self.restart(hooks=self.make_hooks(mode="manual"))
        self.assertEqual(self.json("GET", "/api/dashboard")[1]["fetch_mode"], "manual")

    def test_dashboard_fetch_mode_none_without_hooks(self):
        self.assertIsNone(self.json("GET", "/api/dashboard")[1]["fetch_mode"])

    def test_item_post_uses_fetch_mode(self):
        self.restart(hooks=self.make_hooks(mode="manual"))
        c = self.db_conn()
        add_item(c, ITEM, None, "2026-12-01T00:00:00")
        with c:
            c.execute("UPDATE items SET last_attempt_at = ?", ("2026-12-13T09:15:01",))
        status, data = self.post(f"/api/items/{ITEM}/open")
        self.assertEqual(status, 200)
        self.assertEqual(self.get.calls, [])
        self.assertFalse(data["item"]["overdue"])

    def test_dashboard_and_assets(self):
        status, data = self.json("GET", "/api/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual((data["generated_at"], data["items"]), (T0, []))
        r, body = self.request("GET", "/")
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "text/html; charset=utf-8"))
        html = body.decode("utf-8")
        for needle in ('id="top"', 'id="status-detail"', 'id="tiles"', 'id="detail"',
                       "/assets/chart.umd.min.js", "/assets/aggregate.js",
                       "/assets/report.js", "/assets/report.css"):
            self.assertIn(needle, html)
        self.assertNotIn('id="data"', html)
        for path in ("/", "/assets/report.js", "/api/dashboard", "/nope"):
            r, _ = self.request("GET", path)
            self.assertEqual(r.getheader("X-Frame-Options"), "DENY", path)
            self.assertEqual(r.getheader("Content-Security-Policy"), "frame-ancestors 'none'", path)
        r, body = self.request("GET", "/assets/report.js")
        self.assertEqual((r.status, r.getheader("Content-Type")),
                         (200, "application/javascript; charset=utf-8"))
        self.assertEqual(body, (Path(rotracker.__file__).parent / "report_assets" / "report.js").read_bytes())
        r, _ = self.request("GET", "/assets/report.css")
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "text/css; charset=utf-8"))
        self.assertEqual(self.request("GET", "/assets/aggregate.js")[0].status, 200)
        self.assertEqual(self.request("GET", "/assets/x.js")[0].status, 404)
        self.assertEqual(self.request("GET", "/assets/../server.py")[0].status, 404)
        self.assertEqual(self.request("GET", "/nope")[0].status, 404)

    def test_rejects_wrong_host(self):
        r, _ = self.request("GET", "/api/dashboard", headers={"Host": f"evil.example:{self.port}"})
        self.assertEqual(r.status, 403)
        r, _ = self.request("GET", "/api/dashboard", headers={"Host": "localhost:1"})
        self.assertEqual(r.status, 403)
        r, _ = self.request("GET", "/api/dashboard", headers={"Host": f"localhost:{self.port}"})
        self.assertEqual(r.status, 200)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.putrequest("GET", "/api/dashboard", skip_host=True)
            c.endheaders()
            self.assertEqual(c.getresponse().status, 403)
        finally:
            c.close()

    def test_post_needs_header(self):
        status, _ = self.json("POST", "/api/items", {"item_id": ITEM})
        self.assertEqual(status, 403)
        status, _ = self.json("GET", "/api/search?q=" + quote("トリスカード"))
        self.assertEqual(status, 403)
        self.assertEqual(self.get.calls, [])
        status, _ = self.json("POST", "/api/items", {"item_id": ITEM}, headers={"X-RO-Tracker": "0"})
        self.assertEqual(status, 403)

    def test_bad_bodies(self):
        for body in ({}, {"item_id": "25865"}, {"item_id": True}, {"item_id": 1.0}, {"item_id": 0},
                     {"item_id": -3}, {"item_id": ITEM, "name": 5}, [ITEM]):
            with self.subTest(body=body):
                self.assertEqual(self.post("/api/items", body)[0], 400)
        self.assertEqual(self.post("/api/items", {"item_id": 2**63})[0], 400)
        self.assertEqual(self.post("/api/items", raw=b"{not json")[0], 400)
        self.assertEqual(self.post("/api/items", raw=b"\xff\xfe")[0], 400)
        r, _ = self.request("POST", "/api/items", raw=b"x" * 5000, headers=TRACKER)
        self.assertEqual(r.status, 413)
        self.assertEqual(self.get.calls, [])

    def test_add_fetches_and_counts_as_open(self):
        status, data = self.post("/api/items", {"item_id": ITEM, "name": "テスト"})
        self.assertEqual(status, 200)
        self.assertIsNone(data["note"])
        self.assertEqual((data["item"]["item_id"], data["item"]["name"]), (ITEM, "テスト"))
        self.assertTrue(data["item"]["trades"])
        self.assertEqual(self.get.calls, [ITEM])
        c = self.db_conn()
        self.assertEqual(get_item(c, ITEM)["last_viewed_at"], T0)
        self.assertEqual([tuple(r) for r in c.execute("SELECT item_id, source FROM fetch_runs")],
                         [(ITEM, "screen")])

    def test_open_unknown_404_removed_409_no_fetch(self):
        status, _ = self.post(f"/api/items/{ITEM}/open")
        self.assertEqual(status, 404)
        c = self.db_conn()
        add_item(c, ITEM, None, T0)
        status, _ = self.post(f"/api/items/{ITEM}/remove")
        self.assertEqual(status, 200)
        status, data = self.post(f"/api/items/{ITEM}/open")
        self.assertEqual((status, data), (409, {"error": "このアイテムは外されています。検索から追加してください"}))
        self.assertEqual(self.get.calls, [])
        self.assertEqual(self.post("/api/items/abc/open")[0], 404)
        self.assertEqual(self.post("/api/items/0/open")[0], 404)

    def test_ack_gaps(self):
        c = self.db_conn()
        add_item(c, ITEM, None, "2026-12-01T00:00:00")
        record_run(c, RunRecord("2026-12-13T09:00:00", ITEM, "ok", 1000, 1000, 0, "possible_gap", None))
        path = f"/api/items/{ITEM}/ack-gaps"
        for bad in ({}, {"run_id": 0}, {"run_id": "1"}, {"run_id": True}, {"run_id": 2**63}):
            with self.subTest(body=bad):
                self.assertEqual(self.post(path, bad)[0], 400)
        self.assertEqual(self.json("POST", path, {"run_id": 1})[0], 403)
        self.assertEqual(self.post(f"/api/items/{OTHER}/ack-gaps", {"run_id": 1})[0], 404)
        self.assertIsNone(get_item(c, ITEM)["gap_ack_run_id"])
        status, data = self.post(path, {"run_id": 1})
        self.assertEqual(status, 200)
        self.assertEqual([(p["id"], p["open"]) for p in data["item"]["problems"]], [(1, False)])
        self.assertEqual(get_item(c, ITEM)["last_viewed_at"], "2026-12-01T00:00:00")
        self.assertEqual(self.get.calls, [])

    def test_open_fetches_and_resumes_paused(self):
        c = self.db_conn()
        add_item(c, ITEM, None, "2026-12-01T00:00:00")
        with c:
            c.execute("UPDATE items SET status='paused', paused_at='2026-12-10T00:00:00'")
        status, data = self.post(f"/api/items/{ITEM}/open")
        self.assertEqual((status, data["note"], data["item"]["status"]), (200, None, "active"))
        self.assertEqual(self.get.calls, [ITEM])
        self.assertEqual(get_item(c, ITEM)["last_viewed_at"], T0)

    def test_remove_twice_ok(self):
        self.assertEqual(self.post(f"/api/items/{ITEM}/remove")[0], 404)
        add_item(self.db_conn(), ITEM, None, T0)
        self.assertEqual(self.post(f"/api/items/{ITEM}/remove"), (200, {}))
        self.assertEqual(self.post(f"/api/items/{ITEM}/remove"), (200, {}))
        self.assertEqual(self.json("GET", "/api/dashboard")[1]["items"], [])

    def test_add_active_or_paused_keeps_order(self):
        c = self.db_conn()
        add_item(c, ITEM, None, "2026-12-13T08:00:00")
        add_item(c, OTHER, None, "2026-12-13T09:00:00")
        with c:
            c.execute("UPDATE items SET last_attempt_at = ?", (T0,))  # within the guard: no fetch
        status, data = self.post("/api/items", {"item_id": ITEM})
        self.assertEqual((status, data["note"]), (200, None))
        with c:
            c.execute("UPDATE items SET status='paused', paused_at=? WHERE item_id=?", (T0, ITEM))
        status, data = self.post("/api/items", {"item_id": ITEM})
        self.assertEqual((status, data["item"]["status"]), (200, "active"))
        ids = [i["item_id"] for i in self.json("GET", "/api/dashboard")[1]["items"]]
        self.assertEqual(ids, [ITEM, OTHER])
        self.assertEqual(self.get.calls, [])

    def test_open_recent_returns_without_fetch(self):
        c = self.db_conn()
        add_item(c, ITEM, None, T0)
        with c:
            c.execute("UPDATE items SET last_attempt_at = ?", ("2026-12-13T09:15:01",))
        status, data = self.post(f"/api/items/{ITEM}/open")
        self.assertEqual((status, data["note"]), (200, None))
        self.assertEqual(data["item"]["item_id"], ITEM)
        self.assertEqual(self.get.calls, [])

    def test_open_crowded(self):
        self.server.shutdown()
        self.server.server_close()
        self.start(screen_wait=0.1)
        c = self.db_conn()
        add_item(c, ITEM, None, T0)
        self.hold_slot()
        status, data = self.post(f"/api/items/{ITEM}/open")
        self.assertEqual((status, data["note"]), (200, "crowded"))
        self.assertEqual(self.get.calls, [])
        self.assertIsNone(get_item(c, ITEM)["last_attempt_at"])

    def test_default_screen_wait_is_60(self):
        s = make_server(self.db, 0)
        try:
            self.assertEqual(s.screen_wait, 60)
            self.assertEqual(s.server_address[0], "127.0.0.1")
        finally:
            s.server_close()

    def test_remove_then_readd_within_guard_no_fetch(self):
        self.assertEqual(self.post("/api/items", {"item_id": ITEM})[0], 200)
        self.assertEqual(self.post(f"/api/items/{ITEM}/remove")[0], 200)
        status, data = self.post("/api/items", {"item_id": ITEM})
        self.assertEqual((status, data["note"], data["item"]["status"]), (200, None, "active"))
        self.assertEqual(self.get.calls, [ITEM])
        self.now.t = "2026-12-13T14:45:00"
        self.assertEqual(self.post("/api/items", {"item_id": ITEM})[0], 200)
        self.assertEqual(self.get.calls, [ITEM, ITEM])

    def test_search_codes(self):
        status, data = self.json("GET", "/api/search?q=" + quote(" ア "), headers=TRACKER)
        self.assertEqual(status, 400)
        self.assertIn("error", data)
        status, data = self.json("GET", "/api/search?q=" + quote("トリスカード"), headers=TRACKER)
        self.assertEqual(status, 200)
        self.assertEqual(set(data), {"candidates", "cached"})
        self.assertFalse(data["cached"])
        self.assertTrue(data["candidates"])
        self.get.search_override = b"<html>"
        with self.assertLogs("rotracker.server", level="WARNING"):
            status, data = self.json("GET", "/api/search?q=" + quote("スカイ"), headers=TRACKER)
        self.assertEqual(status, 502)
        self.assertIn("error", data)
        self.get.search_override = None
        self.server.shutdown()
        self.server.server_close()
        self.start(screen_wait=0.1)
        self.hold_slot()
        calls = len(self.get.calls)
        status, data = self.json("GET", "/api/search?q=" + quote("スカイ"), headers=TRACKER)
        self.assertEqual(status, 503)
        self.assertIn("error", data)
        self.assertEqual(len(self.get.calls), calls)

    def test_no_cors_headers(self):
        for method, path, body, headers in (
                ("GET", "/api/dashboard", None, {"Origin": "http://evil.example"}),
                ("POST", "/api/items", {"item_id": ITEM}, {"Origin": "http://evil.example", **TRACKER}),
                ("OPTIONS", "/api/items", None, {"Origin": "http://evil.example"})):
            r, _ = self.request(method, path, body, headers)
            self.assertFalse([h for h in r.getheaders() if h[0].lower().startswith("access-control-")])

    def test_unexpected_error_is_500_without_traceback(self):
        logger = logging.getLogger("rotracker.server")
        with mock.patch("rotracker.server.build_dashboard", side_effect=RuntimeError("secret")), \
                self.assertLogs(logger, level="ERROR"):
            status, data = self.json("GET", "/api/dashboard")
        self.assertEqual((status, data), (500, {"error": "internal"}))


class ServeCommandTest(unittest.TestCase):
    def test_config_error_exits_2(self):
        from rotracker.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.yaml"
            bad.write_text("items: []\n", encoding="utf-8")
            args = ["serve", "--port", "0", "--config", str(bad), "--db", str(Path(tmp) / "m.db"),
                    "--log-dir", str(Path(tmp) / "logs")]
            with mock.patch("sys.stderr", io.StringIO()), \
                    mock.patch("rotracker.cli.make_server") as ms:
                self.assertEqual(main(args), 2)
            ms.assert_not_called()
            for h in list(logging.getLogger("rotracker").handlers):
                logging.getLogger("rotracker").removeHandler(h)
                h.close()

    def test_serve_imports_and_starts(self):
        from rotracker.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text(f"items:\n  - id: {ITEM}\n", encoding="utf-8")
            db = Path(tmp) / "m.db"
            args = ["serve", "--port", "0", "--config", str(cfg), "--db", str(db),
                    "--log-dir", str(Path(tmp) / "logs")]
            with mock.patch("sys.stderr", io.StringIO()), \
                    mock.patch("rotracker.cli.make_server") as ms:
                ms.return_value.server_address = ("127.0.0.1", 8765)
                self.assertEqual(main(args, _now=lambda: T0), 0)
            ms.assert_called_once()
            self.assertEqual((ms.call_args.args[0], ms.call_args.args[1]), (db, 0))
            ms.return_value.serve_forever.assert_called_once()
            ms.return_value.server_close.assert_called_once()
            c = connect(db)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)
            c.close()
            for h in list(logging.getLogger("rotracker").handlers):
                logging.getLogger("rotracker").removeHandler(h)
                h.close()


if __name__ == "__main__":
    unittest.main()
