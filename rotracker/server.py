"""Local HTTP server: the dashboard page and its JSON API, on 127.0.0.1 only."""
from __future__ import annotations

import json
import logging
import re
import time
from contextlib import closing
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from rotracker.acquire import attempt_item
import rotracker
from rotracker.api import http_get
from rotracker.dashboard import build_dashboard, item_payload
from rotracker.db import connect
from rotracker.fetch import now_jst
from rotracker.items import ItemNotFound, ItemRemoved, ack_gaps, add_item, open_item, remove_item
from rotracker.search import Crowded, QueryTooShort, SearchFailed, search_items
from rotracker.settings import MODES

log = logging.getLogger(__name__)

ASSETS = Path(__file__).parent / "report_assets"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/assets/report.js": ("report.js", "application/javascript; charset=utf-8"),
    "/assets/chart.umd.min.js": ("chart.umd.min.js", "application/javascript; charset=utf-8"),
    "/assets/aggregate.js": ("aggregate.js", "application/javascript; charset=utf-8"),
    "/assets/report.css": ("report.css", "text/css; charset=utf-8"),
}
# Pages the settings panel may open: the request names one, the URL is always ours.
ABOUT_URLS = {
    "github": "https://github.com/rurute/ro-market-tracker",
    "rotool": "https://rotool.gungho.jp/item/",
}
MAX_BODY = 4096
REMOVED_MESSAGE = "このアイテムは外されています。検索から追加してください"
_ITEM_ACTION = re.compile(r"^/api/items/([1-9][0-9]{0,17})/(open|remove|ack-gaps)$")


@dataclass
class AppHooks:
    """Callbacks the Windows app gives the server; absent when run as plain `serve`."""

    fetch_mode: Callable[[], str]
    get_settings: Callable[[], dict]
    set_settings: Callable[[str, bool], dict]
    show: Callable[[], None]
    open_data_dir: Callable[[], None]
    open_about: Callable[[str], bool] | None = None  # opens one of ABOUT_URLS; False when it could not
    # Updates; None when updating is not available (e.g. no updater).
    update_status: Callable[[], dict] | None = None
    update_check: Callable[[], None] | None = None
    update_install: Callable[[], dict] | None = None
    open_url: Callable[[str], None] | None = None  # returns False when the URL was refused


class _HTTPError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class TrackerServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, db_path: Path, port: int, *, get, sleep, now, clock, slot_kwargs, screen_wait, hooks=None):
        self.db_path = Path(db_path)
        self.get = get
        self.sleep = sleep
        self.now = now
        self.clock = clock
        self.slot_kwargs = slot_kwargs
        self.screen_wait = screen_wait
        self.hooks = hooks
        super().__init__(("127.0.0.1", port), _Handler)
        bound = self.server_address[1]
        self.allowed_hosts = {f"localhost:{bound}", f"127.0.0.1:{bound}"}


class _Handler(BaseHTTPRequestHandler):
    server: TrackerServer

    def log_message(self, format, *args):  # noqa: A002 - signature from BaseHTTPRequestHandler
        log.debug("%s %s", self.address_string(), format % args)

    # --- responses ---

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    # --- dispatch ---

    def do_GET(self):
        self._handle(self._get)

    def do_POST(self):
        self._handle(self._post)

    def do_OPTIONS(self):
        self._handle(lambda path: self._json(405, {"error": "method not allowed"}))

    def _handle(self, route: Callable[[str], None]) -> None:
        self.close_connection = True
        try:
            if self.headers.get("Host") not in self.server.allowed_hosts:
                raise _HTTPError(403, "forbidden")
            route(urlsplit(self.path).path)
        except _HTTPError as e:
            self._json(e.status, {"error": e.message})
        except Exception:
            log.exception("unexpected error handling %s %s", self.command, self.path)
            self._json(500, {"error": "internal"})

    def _require_tracker_header(self) -> None:
        if self.headers.get("X-RO-Tracker") != "1":
            raise _HTTPError(403, "forbidden")

    def _get(self, path: str) -> None:
        if path in STATIC:
            name, ctype = STATIC[path]
            self._send(200, (ASSETS / name).read_bytes(), ctype)
        elif path == "/api/dashboard":
            with self._conn() as conn:
                self._json(200, build_dashboard(conn, self.server.now(), self._fetch_mode()))
        elif path == "/api/settings":
            self._require_tracker_header()
            hooks = self.server.hooks
            if hooks is None:
                self._json(200, {"available": False, "version": rotracker.__version__})
            else:
                self._json(200, {"available": True, "version": rotracker.__version__, **hooks.get_settings()})
        elif path == "/api/update":
            self._require_tracker_header()
            status = self._update_hook("update_status", required=False)
            if status is None:
                self._json(200, {"available": False, "current": rotracker.__version__})
            else:
                self._json(200, status())
        elif path == "/api/search":
            self._require_tracker_header()
            self._search()
        else:
            raise _HTTPError(404, "not found")

    def _post(self, path: str) -> None:
        if path == "/api/items":
            self._require_tracker_header()
            item_id, name = self._add_body(self._json_body())
            with self._conn() as conn:
                add_item(conn, item_id, name, self.server.now())
                self._attempt_and_reply(conn, item_id)
            return
        if path == "/api/settings":
            self._require_tracker_header()
            self._set_settings()
            return
        if path in ("/api/app/show", "/api/app/open-data-dir"):
            self._require_tracker_header()
            hooks = self.server.hooks
            if hooks is not None:
                (hooks.show if path == "/api/app/show" else hooks.open_data_dir)()
            self._json(200, {"available": hooks is not None})
            return
        if path == "/api/app/open-about":
            self._require_tracker_header()
            self._open_about()
            return
        if path in ("/api/update/check", "/api/update/install", "/api/update/open-page"):
            self._require_tracker_header()
            self._update_post(path)
            return
        m = _ITEM_ACTION.match(path)
        if m is None:
            raise _HTTPError(404, "not found")
        self._require_tracker_header()
        item_id, action = int(m.group(1)), m.group(2)
        with self._conn() as conn:
            try:
                if action == "remove":
                    remove_item(conn, item_id, self.server.now())
                    self._json(200, {})
                    return
                if action == "ack-gaps":
                    run_id = self._json_body().get("run_id")
                    if type(run_id) is not int or not 0 < run_id < 2**63:
                        raise _HTTPError(400, "run_id must be a positive integer")
                    ack_gaps(conn, item_id, run_id)
                    self._json(200, {"item": item_payload(conn, item_id, self.server.now(), self._fetch_mode())})
                    return
                open_item(conn, item_id, self.server.now())
                self._attempt_and_reply(conn, item_id)
            except ItemNotFound:
                raise _HTTPError(404, "not found") from None
            except ItemRemoved:
                raise _HTTPError(409, REMOVED_MESSAGE) from None

    # --- handlers ---

    def _conn(self):
        return closing(connect(self.server.db_path))

    def _fetch_mode(self) -> str | None:
        hooks = self.server.hooks
        return hooks.fetch_mode() if hooks is not None else None

    def _update_hook(self, name: str, required: bool = True):
        hooks = self.server.hooks
        hook = getattr(hooks, name, None) if hooks is not None else None
        if hook is None and required:
            raise _HTTPError(404, "not found")
        return hook

    def _update_post(self, path: str) -> None:
        if path == "/api/update/check":
            check, status = self._update_hook("update_check"), self._update_hook("update_status")
            check()
            self._json(200, status())
        elif path == "/api/update/install":
            result = self._update_hook("update_install")()
            self._json(200 if result.get("ok") else 409, result)
        else:
            # The URL comes only from our own status, never from the request.
            status, open_url = self._update_hook("update_status"), self._update_hook("open_url")
            url = status().get("release_url")
            ok = bool(url) and open_url(url) is not False
            self._json(200, {"ok": ok})

    def _open_about(self) -> None:
        hooks = self.server.hooks
        if hooks is None or hooks.open_about is None:
            raise _HTTPError(404, "not found")
        target = self._json_body().get("target")
        if not isinstance(target, str) or target not in ABOUT_URLS:
            raise _HTTPError(400, "target is invalid")
        self._json(200, {"ok": hooks.open_about(ABOUT_URLS[target])})

    def _set_settings(self) -> None:
        body = self._json_body()
        mode, autostart = body.get("mode"), body.get("autostart")
        if not isinstance(mode, str) or mode not in MODES:
            raise _HTTPError(400, "mode is invalid")
        if type(autostart) is not bool:
            raise _HTTPError(400, "autostart must be a boolean")
        hooks = self.server.hooks
        if hooks is None:
            raise _HTTPError(404, "not found")
        result = hooks.set_settings(mode, autostart)
        self._json(200 if result.get("ok") else 502, result)

    def _attempt_and_reply(self, conn, item_id: int) -> None:
        s = self.server
        out = attempt_item(conn, s.db_path, item_id, source="screen", attempt_time=None, now=s.now,
                           wait_max=s.screen_wait, get=s.get, sleep=s.sleep, clock=s.clock,
                           slot_kwargs=s.slot_kwargs)
        note = None if out.note == "recent" else out.note
        self._json(200, {"item": item_payload(conn, item_id, s.now(), self._fetch_mode()), "note": note})

    def _search(self) -> None:
        s = self.server
        qs = parse_qs(urlsplit(self.path).query, encoding="utf-8", errors="replace")
        q = qs.get("q", [""])[0]
        with self._conn() as conn:
            try:
                result = search_items(conn, s.db_path, q, now=s.now(), get=s.get, sleep=s.sleep,
                                      slot_kwargs=s.slot_kwargs, wait_max=s.screen_wait)
            except QueryTooShort:
                raise _HTTPError(400, "2 文字以上で検索してください") from None
            except SearchFailed as e:
                log.warning("search failed: %s", e)
                raise _HTTPError(502, "検索に失敗しました。時間をおいて試してください") from None
            except Crowded:
                raise _HTTPError(503, "混み合っています。時間をおいて試してください") from None
        self._json(200, result)

    def _json_body(self) -> dict:
        length = self.headers.get("Content-Length")
        if length is None or not (length.isascii() and length.isdigit()):
            raise _HTTPError(400, "Content-Length is required")
        if int(length) > MAX_BODY:
            raise _HTTPError(413, "body too large")
        try:
            body = json.loads(self.rfile.read(int(length)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise _HTTPError(400, "body must be JSON") from None
        if not isinstance(body, dict):
            raise _HTTPError(400, "body must be a JSON object")
        return body

    def _add_body(self, body: dict) -> tuple[int, str | None]:
        item_id = body.get("item_id")
        if type(item_id) is not int or not 0 < item_id < 2**63:
            raise _HTTPError(400, "item_id must be a positive integer")
        name = body.get("name")
        if "name" in body and not isinstance(name, str):
            raise _HTTPError(400, "name must be a string")
        return item_id, name


def make_server(
    db_path: Path,
    port: int,
    *,
    get=http_get,
    sleep=time.sleep,
    now=now_jst,
    clock=time.time,
    slot_kwargs: dict | None = None,
    screen_wait: float = 60.0,
    hooks: AppHooks | None = None,
) -> ThreadingHTTPServer:
    return TrackerServer(db_path, port, get=get, sleep=sleep, now=now, clock=clock,
                         slot_kwargs=slot_kwargs, screen_wait=screen_wait, hooks=hooks)
