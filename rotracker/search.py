"""Item name search against the official site, cached for SEARCH_TTL."""
from __future__ import annotations

import json
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from rotracker.api import FetchError, fetch_json_list
from rotracker.cards import SEARCH_URL
from rotracker.items import get_item
from rotracker.schedule import SEARCH_TTL
from rotracker.slot import RequestSlot, SlotBusy, new_holder, run_with_slot

MIN_QUERY_LENGTH = 2


class QueryTooShort(Exception):
    pass


class SearchFailed(Exception):
    pass


class Crowded(Exception):
    pass


def normalize_query(q: str) -> str:
    return unicodedata.normalize("NFKC", q).strip()


def _parse_rows(rows: list) -> list[dict]:
    found: dict[int, str] = {}
    for r in rows:
        if not isinstance(r, dict) or str(r.get("make_flag")) != "0":
            continue
        try:
            item_id = int(r["item_id"])
        except (KeyError, TypeError, ValueError):
            continue
        name = r.get("item_name")
        if isinstance(name, str):
            found.setdefault(item_id, name)
    return [{"item_id": i, "name": n} for i, n in found.items()]


def search_items(conn: sqlite3.Connection, db_path: Path, q: str, *, now: str, get, sleep,
                 slot_kwargs: dict | None = None, wait_max: float = 60) -> dict:
    query = normalize_query(q)
    if len(query) < MIN_QUERY_LENGTH:
        raise QueryTooShort(query)
    row = conn.execute("SELECT results, searched_at FROM search_cache WHERE query = ?", (query,)).fetchone()
    results = None
    if row is not None and datetime.fromisoformat(now) - datetime.fromisoformat(row["searched_at"]) < SEARCH_TTL:
        results, cached = json.loads(row["results"]), True
    if results is None:
        cached = False
        slot = RequestSlot(db_path, new_holder(), **(slot_kwargs or {}))
        try:
            rows = run_with_slot(slot, wait_max, fetch_json_list,
                                 SEARCH_URL.format(name=quote(query, safe="")), get, sleep)
        except SlotBusy as e:
            raise Crowded(str(e)) from e
        except FetchError as e:
            raise SearchFailed(str(e)) from e
        results = _parse_rows(rows)
        with conn:
            conn.execute("INSERT OR REPLACE INTO search_cache (query, results, searched_at) VALUES (?, ?, ?)",
                         (query, json.dumps(results, ensure_ascii=False), now))
    candidates = []
    for r in results:
        item = get_item(conn, r["item_id"])
        status = item["status"] if item is not None and item["status"] in ("active", "paused") else "none"
        candidates.append({**r, "status": status})
    return {"candidates": candidates, "cached": cached}
