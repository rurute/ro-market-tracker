from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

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
