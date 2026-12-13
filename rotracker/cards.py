"""Card-adjusted prices: look up each card's market price once and subtract it."""
from __future__ import annotations

import logging
import sqlite3
import statistics
import time
from datetime import datetime, timedelta
from typing import Callable
from urllib.parse import quote

from rotracker.api import FetchError, fetch_json_list, fetch_trades, http_get
from rotracker.db import CARD_STATUS_RETRY
from rotracker.normalize import BadTradeRow, is_card_name, normalize_trade
from rotracker.slot import SlotBusy

log = logging.getLogger("rotracker.cards")

SEARCH_URL = "https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name={name}"
PRICE_WINDOW_DAYS = 7
STATUSES = ("ok", "not_found", "no_trades", "fetch_failed", "invalid")
# When cards on one trade disagree, the first status in this order wins.
_PRECEDENCE = ("fetch_failed", "not_found", "no_trades")

Getter = Callable[[str], bytes]
Sleeper = Callable[[float], None]


def search_card_id(name: str, get: Getter, sleep: Sleeper) -> int | None:
    rows = fetch_json_list(SEARCH_URL.format(name=quote(name, safe="")), get, sleep)
    matches = [r for r in rows if isinstance(r, dict) and r.get("item_name") == name]
    if not matches:
        return None
    preferred = [r for r in matches if str(r.get("make_flag")) == "0"] or matches
    try:
        return int(preferred[0]["item_id"])
    except (KeyError, TypeError, ValueError) as e:
        raise FetchError(f"unexpected search row: {preferred[0]!r}") from e


def resolve_card_id(conn: sqlite3.Connection, name: str, now: str, get: Getter, sleep: Sleeper) -> int | None:
    row = conn.execute("SELECT item_id FROM card_items WHERE name = ?", (name,)).fetchone()
    if row is not None:
        return row[0]
    card_id = search_card_id(name, get, sleep)
    with conn:
        conn.execute("INSERT OR REPLACE INTO card_items (name, item_id, looked_up_at) VALUES (?, ?, ?)",
                     (name, card_id, now))
    return card_id


def card_market_price(card_id: int, now: str, get: Getter, sleep: Sleeper) -> float | None:
    trades = []
    for raw in fetch_trades(card_id, get=get, sleep=sleep):
        try:
            trades.append(normalize_trade(raw, card_id))
        except BadTradeRow:
            continue
    if not trades:
        return None
    since = (datetime.fromisoformat(now) - timedelta(days=PRICE_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    recent = [t.unit_price for t in trades if t.log_date >= since]
    return statistics.median(recent or [t.unit_price for t in trades])


def price_pending_cards(
    conn: sqlite3.Connection,
    now: str,
    get: Getter = http_get,
    sleep: Sleeper = time.sleep,
    interval: float = 2.0,
    gate: Callable[..., object] | None = None,
) -> dict[str, int]:
    placeholders = ", ".join("?" * len(CARD_STATUS_RETRY))
    rows = conn.execute(
        f"SELECT id, unit_price, card1, card2, card3, card4 FROM trades"
        f" WHERE card_status IN ({placeholders}) ORDER BY id",
        CARD_STATUS_RETRY,
    ).fetchall()
    counts = {s: 0 for s in STATUSES} | {"checked": len(rows), "searches": 0, "lookups": 0}
    known: dict[str, float | str] = {}  # card name -> market price, or a failure status
    busy = False  # once the request slot was busy, send no more requests in this run

    def request(fn, *args):
        if gate is not None:
            return gate(fn, *args)
        sleep(interval)
        return fn(*args)

    def card_result(name: str) -> float | str:
        nonlocal busy
        if name in known:
            return known[name]
        try:
            if busy:
                raise SlotBusy("skipped: request slot was busy earlier in this run")
            cached = conn.execute("SELECT 1 FROM card_items WHERE name = ?", (name,)).fetchone()
            if cached is None:
                counts["searches"] += 1
                card_id = request(resolve_card_id, conn, name, now, get, sleep)
            else:
                card_id = resolve_card_id(conn, name, now, get, sleep)
            if card_id is None:
                result: float | str = "not_found"
            else:
                counts["lookups"] += 1
                price = request(card_market_price, card_id, now, get, sleep)
                result = "no_trades" if price is None else price
        except FetchError as e:
            busy = busy or isinstance(e, SlotBusy)
            log.warning("card %r lookup failed: %s", name, e)
            result = "fetch_failed"
        known[name] = result
        return result

    updates = []
    for r in rows:
        cards = [c for c in (r["card1"], r["card2"], r["card3"], r["card4"]) if is_card_name(c)]
        results = [card_result(c) for c in cards]
        failures = {x for x in results if isinstance(x, str)}
        status = next((s for s in _PRECEDENCE if s in failures), None)
        value = adjusted = None
        if status is None:
            value = float(sum(results))
            adjusted = r["unit_price"] - value
            status = "ok" if adjusted > 0 else "invalid"
            if status != "ok":
                value = adjusted = None
        counts[status] += 1
        updates.append((status, value, adjusted, r["id"]))
    with conn:
        conn.executemany(
            "UPDATE trades SET card_status = ?, card_value = ?, adjusted_unit_price = ? WHERE id = ?", updates
        )
    return counts
