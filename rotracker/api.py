"""Fetch trade history from the official RO tool's JSON API."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Callable

API_URL = "https://rotool.gungho.jp/item_trade_log_filtered_search/?item_id={item_id}&make_flag=0"
USER_AGENT = "ro-market-tracker/0.1"
RETRY_WAIT_SECONDS = 5


class FetchError(Exception):
    pass


def http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise urllib.error.HTTPError(url, resp.status, "unexpected status", resp.headers, None)
        return resp.read()


def _fetch_once(url: str, get: Callable[[str], bytes]) -> list[dict]:
    try:
        body = get(url)
    except (OSError, urllib.error.URLError) as e:  # HTTPError is a URLError
        raise FetchError(f"request failed: {e}") from e
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError) as e:
        head = body[:60].decode("utf-8", "replace") if isinstance(body, bytes) else str(body)[:60]
        raise FetchError(f"response is not JSON: {head!r}") from e
    if data == "none":
        return []
    if not isinstance(data, list):
        raise FetchError(f"unexpected JSON type: {type(data).__name__}")
    return data


def fetch_json_list(
    url: str,
    get: Callable[[str], bytes] = http_get,
    sleep: Callable[[float], None] = time.sleep,
) -> list:
    """GET a JSON list ("none" means empty), retrying once after a short wait."""
    try:
        return _fetch_once(url, get)
    except FetchError:
        sleep(RETRY_WAIT_SECONDS)
    return _fetch_once(url, get)


def fetch_trades(
    item_id: int,
    get: Callable[[str], bytes] = http_get,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict]:
    return fetch_json_list(API_URL.format(item_id=item_id), get, sleep)
