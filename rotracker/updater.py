from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

log = logging.getLogger("rotracker")

DEFAULT_URL = "https://api.github.com/repos/rurute/ro-market-tracker/releases/latest"
ENV_URL = "ROTRACKER_UPDATE_URL"
FIRST_DELAY = 60.0
INTERVAL = 21600.0
MAX_FAILURES = 3

MSG_READY = "更新の準備ができました v{latest}"
MSG_NOTIFY = "新しい版 v{latest} があります"
MSG_FAILED = "v{version} に更新できませんでした。ログ: {log}"
MSG_BUSY = "取得の途中です。終わってから押してください"
MSG_UP_TO_DATE = "最新です"
MSG_CHECKING = "確認しています…"
MSG_DOWNLOADING = "ダウンロードしています… {percent}%"
MSG_LAUNCH_FAILED = "更新を始められませんでした: {}"
MSG_UPDATING_APP = "更新しています。少し待ってから開いてください"
MSG_CHECK_FAILED = "確認できませんでした: {}"
MSG_DOWNLOAD_FAILED = "ダウンロードできませんでした: {}"
MSG_RECHECK_FAILED = "更新のファイルを確かめられませんでした。もう一度ダウンロードします"

TIMEOUT = 30.0
CHUNK = 64 * 1024
ATTEMPT_FILE = "attempt.json"
_SETUP_RE = re.compile(r"ROMarketTracker-setup-(.+)\.exe")

_VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Release:
    version: str
    html_url: str
    setup_url: str | None
    sha256: str | None


def parse_version(s: str) -> tuple[int, int, int] | None:
    if not isinstance(s, str):
        return None
    if s.startswith("v"):
        s = s[1:]
    if not _VERSION_RE.fullmatch(s):
        return None
    a, b, c = (int(x) for x in s.split("."))
    return (a, b, c)


def setup_name(version: str) -> str:
    return f"ROMarketTracker-setup-{version}.exe"


def url_allowed(url: object, allow_http: bool) -> bool:
    if not isinstance(url, str):
        return False
    return url.startswith("https://") or (allow_http and url.startswith("http://"))


def update_source(env: Mapping[str, str]) -> tuple[str, bool]:
    url = env.get(ENV_URL)
    if url:
        return url, True
    return DEFAULT_URL, False


def _parse_digest(digest: object) -> str | None:
    if not isinstance(digest, str) or not digest.startswith("sha256:"):
        return None
    hex_ = digest[len("sha256:"):].lower()
    return hex_ if _SHA256_RE.fullmatch(hex_) else None


def pick_release(body: object, current: str, allow_http: bool) -> Release | None:
    """The latest release if newer than `current`, else None (also for malformed input)."""
    if not isinstance(body, dict):
        return None
    tag = body.get("tag_name")
    latest = parse_version(tag) if isinstance(tag, str) else None
    cur = parse_version(current)
    if latest is None or cur is None or latest <= cur:
        return None
    html_url = body.get("html_url")
    if not url_allowed(html_url, allow_http):
        return None
    version = tag[1:] if tag.startswith("v") else tag
    setup_url = sha256 = None
    assets = body.get("assets")
    if isinstance(assets, list):
        want = setup_name(version)
        for a in assets:
            if not isinstance(a, dict) or a.get("name") != want:
                continue
            digest = _parse_digest(a.get("digest"))
            url = a.get("browser_download_url")
            if digest is not None and url_allowed(url, allow_http):
                setup_url, sha256 = url, digest
            break
    return Release(version, html_url, setup_url, sha256)


def setup_args(silent: bool, relaunch: bool, log: Path) -> list[str]:
    args = ["/VERYSILENT" if silent else "/SILENT", "/SUPPRESSMSGBOXES",
            "/NORESTART", f"/LOG={log}"]
    if relaunch:
        args.append("/RELAUNCH=1")
    return args


def install_kind(exe: Path) -> str:
    return "installed" if (Path(exe).parent / "unins000.exe").exists() else "zip"


def _user_agent(version: str) -> str:
    return f"ROMarketTracker/{version}"


def http_get_json(url: str, current: str) -> object:
    req = urllib.request.Request(url, headers={
        "User-Agent": _user_agent(current), "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        if not 200 <= resp.status < 300:
            raise OSError(f"HTTP {resp.status}")
        return json.loads(resp.read().decode("utf-8"))


def http_download(url: str, dest: Path, progress: Callable[[int, int | None], None]) -> None:
    from rotracker import __version__
    req = urllib.request.Request(url, headers={"User-Agent": _user_agent(__version__)})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        if not 200 <= resp.status < 300:
            raise OSError(f"HTTP {resp.status}")
        length = resp.headers.get("Content-Length")
        total = int(length) if length and length.isdigit() else None
        done = 0
        with open(dest, "wb") as f:
            while chunk := resp.read(CHUNK):
                f.write(chunk)
                done += len(chunk)
                progress(done, total)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _matches(path: Path, sha256: str) -> bool:
    try:
        return _sha256(path) == sha256
    except OSError as e:
        log.warning("update: cannot hash %s: %s", path, e)
        return False


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        log.warning("update: cannot remove %s: %s", path, e)


class Updater:
    """Update check/download state machine.

    `_check_lock` (taken non-blocking) makes checks exclusive; `_lock` guards all state below,
    which the HTTP threads and the update JobLoop thread read and write. Network I/O and hashing
    never happen while `_lock` is held.
    """

    def __init__(self, *, current: str, kind: str, updates_dir: Path, log_dir: Path,
                 url: str, allow_http: bool,
                 get_json: Callable[[str], object],
                 download: Callable[[str, Path, Callable[[int, int | None], None]], None],
                 now: Callable[[], str]):
        self.current = current
        self.kind = kind
        self.updates_dir = Path(updates_dir)
        self.log_dir = Path(log_dir)
        self.url = url
        self.allow_http = allow_http
        self._get_json = get_json
        self._download = download
        self._now = now
        self._check_lock = threading.Lock()
        self._lock = threading.Lock()
        self._state = "idle"
        self._release: Release | None = None
        self._percent: int | None = None
        self._message: str | None = None        # reason of a manual check failure / "最新です"
        self._ready_path: Path | None = None
        self._attempt: dict | None = None       # contents of attempt.json, as last read/written
        self._failure: str | None = None        # MSG_FAILED for the previous install attempt

    # ---- attempt.json ----

    @property
    def _attempt_path(self) -> Path:
        return self.updates_dir / ATTEMPT_FILE

    def _write_attempt(self, data: dict) -> None:
        self.updates_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._attempt_path.with_name(ATTEMPT_FILE + ".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._attempt_path)
        except OSError:
            _remove(tmp)
            raise

    def _read_attempt(self) -> dict | None:
        try:
            data = json.loads(self._attempt_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except OSError as e:
            # Unreadable for now (locked, denied): keep it, or the failure count would be lost.
            log.warning("update: cannot read %s: %s", ATTEMPT_FILE, e)
            return None
        except ValueError as e:
            log.warning("update: broken %s: %s", ATTEMPT_FILE, e)
            _remove(self._attempt_path)
            return None
        ok = (isinstance(data, dict) and parse_version(data.get("version")) is not None
              and isinstance(data.get("log"), str) and isinstance(data.get("failures"), int)
              and not isinstance(data.get("failures"), bool)
              and isinstance(data.get("pending"), bool))
        if not ok:
            log.warning("update: broken %s", ATTEMPT_FILE)
            _remove(self._attempt_path)
            return None
        return data

    # ---- lifecycle ----

    def startup(self) -> None:
        self._cleanup()
        data = self._read_attempt()
        if data is None:
            return
        if parse_version(data["version"]) <= parse_version(self.current):
            log.info("update: v%s is installed", data["version"])
            _remove(self._attempt_path)
            return
        if data["pending"]:
            data["failures"] += 1
            data["pending"] = False
            log.warning("update: install of v%s failed (%d), log: %s",
                        data["version"], data["failures"], data["log"])
            try:
                self._write_attempt(data)
            except OSError as e:
                log.warning("update: cannot write %s: %s", ATTEMPT_FILE, e)
        with self._lock:
            self._attempt = data
            if data["failures"] > 0:
                self._failure = MSG_FAILED.format(version=data["version"], log=data["log"])

    def _cleanup(self) -> None:
        cur = parse_version(self.current)
        try:
            entries = list(self.updates_dir.iterdir())
        except OSError:
            return
        for p in entries:
            m = _SETUP_RE.fullmatch(p.name)
            ver = parse_version(m.group(1)) if m else None
            if p.name.endswith(".part") or p.name == ATTEMPT_FILE + ".tmp" or (ver is not None and cur is not None and ver <= cur):
                _remove(p)

    # ---- check / download ----

    def mark_checking(self) -> None:
        if self._check_lock.locked():   # a check is running; it owns the state (e.g. downloading)
            return
        with self._lock:
            if self._state not in ("ready", "downloading"):
                self._state = "checking"
                self._message = None
                self._percent = None

    def check(self, manual: bool) -> None:
        if not self._check_lock.acquire(blocking=False):
            return
        try:
            with self._lock:
                if self._state == "ready":
                    return
                prev_state, prev_release = self._state, self._release
                self._state, self._message, self._percent = "checking", None, None
            try:
                body = self._get_json(self.url)
            except Exception as e:
                log.warning("update: check failed: %s", e)
                with self._lock:
                    if manual:
                        self._state, self._message = "error", MSG_CHECK_FAILED.format(e)
                    elif prev_state == "notify":    # keep showing what we already knew
                        self._state, self._release = "notify", prev_release
                    else:
                        self._state = "idle"
                return
            rel = pick_release(body, self.current, self.allow_http)
            if rel is None:
                with self._lock:
                    self._state, self._release = "idle", None
                    self._message = MSG_UP_TO_DATE if manual else None
                return
            if self.kind != "installed" or rel.setup_url is None or rel.sha256 is None:
                with self._lock:
                    self._state, self._release = "notify", rel
                return
            self._fetch(rel, manual)
        finally:
            self._check_lock.release()

    def _fetch(self, rel: Release, manual: bool) -> None:
        name = setup_name(rel.version)
        final = self.updates_dir / name
        part = self.updates_dir / (name + ".part")
        if final.exists():
            if _matches(final, rel.sha256):
                self._set_ready(rel, final)
                return
            log.warning("update: %s does not match, downloading again", final)
            _remove(final)
        with self._lock:
            self._state, self._release, self._percent = "downloading", rel, 0

        def progress(done: int, total: int | None) -> None:
            pct = max(0, min(100, done * 100 // total)) if total else None
            with self._lock:
                self._percent = pct

        try:
            self.updates_dir.mkdir(parents=True, exist_ok=True)
            self._download(rel.setup_url, part, progress)
            if not _matches(part, rel.sha256):
                raise ValueError("SHA-256 が合いません")
            os.replace(part, final)
        except Exception as e:
            log.warning("update: download of v%s failed: %s", rel.version, e)
            _remove(part)
            _remove(final)
            with self._lock:
                self._release, self._percent = None, None
                if manual:
                    self._state, self._message = "error", MSG_DOWNLOAD_FAILED.format(e)
                else:
                    self._state = "idle"
            return
        log.info("update: v%s is ready", rel.version)
        self._set_ready(rel, final)

    def _set_ready(self, rel: Release, path: Path) -> None:
        with self._lock:
            self._state, self._release, self._ready_path = "ready", rel, path
            self._percent, self._message = None, None

    # ---- status ----

    def status(self) -> dict:
        with self._lock:
            state, message = self._state, self._message
            rel = self._release
            # A failure for an older version than the release now known no longer matters.
            failure = self._failure
            if failure is not None and rel is not None and self._attempt is not None \
                    and parse_version(rel.version) > parse_version(self._attempt["version"]):
                failure = None
            if failure is not None and not (state == "error" and message):
                message = failure
                if state == "idle":
                    state = "error"
            return {
                "available": True,
                "status": state,
                "current": self.current,
                "latest": rel.version if rel else None,
                "percent": self._percent if state == "downloading" else None,
                "release_url": rel.html_url if rel else None,
                "message": message,
            }

    # ---- install ----

    def prepare_install(self) -> Path | str:
        with self._lock:
            if self._state != "ready" or self._ready_path is None or self._release is None:
                return MSG_RECHECK_FAILED
            path, sha256 = self._ready_path, self._release.sha256
        if _matches(path, sha256):
            return path
        log.warning("update: %s changed since download, removing", path)
        _remove(path)
        with self._lock:
            if self._ready_path == path:
                self._state, self._release, self._ready_path = "idle", None, None
                self._percent, self._message = None, None
        return MSG_RECHECK_FAILED

    def _ready_version(self) -> str:
        with self._lock:
            if self._release is None:
                raise RuntimeError("no release is known")
            return self._release.version

    def log_path(self) -> Path:
        return self.log_dir / f"setup-{self._ready_version()}.log"

    def record_attempt(self, log_file: Path) -> None:
        version = self._ready_version()
        with self._lock:
            prev = self._attempt
        failures = prev["failures"] if prev and prev.get("version") == version else 0
        data = {"version": version, "log": str(log_file), "failures": failures,
                "pending": True, "time": self._now()}
        self._write_attempt(data)
        with self._lock:
            self._attempt, self._failure = data, None

    def cancel_attempt(self) -> None:
        with self._lock:
            data = dict(self._attempt) if self._attempt else None
        if data is None or not data.get("pending"):
            return
        data["pending"] = False
        try:
            self._write_attempt(data)
        except OSError as e:
            log.warning("update: cannot write %s: %s", ATTEMPT_FILE, e)
        with self._lock:
            self._attempt = data

    def auto_install_allowed(self) -> bool:
        with self._lock:
            if self._state != "ready" or self._release is None:
                return False
            a = self._attempt
            if a is None or a.get("version") != self._release.version:
                return True
            return a["failures"] < MAX_FAILURES
