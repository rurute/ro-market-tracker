"""Shared test fakes: fixture HTTP getter and trade seeding."""
import json
import logging
import urllib.parse
from pathlib import Path

from rotracker.db import insert_trades
from rotracker.normalize import assign_trade_keys, normalize_trade

FIXTURES = Path(__file__).parent / "fixtures"
SEARCH_PREFIX = "https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name="
SEARCH_FIXTURE = (FIXTURES / "search_name_tris_card.json").read_bytes()
TRIS_CARD_ID = 300585


def fixture_rows(item_id):
    return json.loads((FIXTURES / f"item_{item_id}.json").read_text(encoding="utf-8"))


class FixtureGet:
    """Fake HTTP: returns the fixture for the item_id in the URL, or an override."""

    card_trades = [dict(json.loads((FIXTURES / "item_25865.json").read_text(encoding="utf-8"))[0],
                        price=1000000, item_count="1", log_date="2026-12-12 10:00:00.000")]

    def __init__(self, overrides=None, search_override=None):
        self.overrides = overrides or {}
        self.search_override = search_override
        self.calls = []

    def __call__(self, url):
        if url.startswith(SEARCH_PREFIX):
            self.calls.append(url)
            if self.search_override is not None:
                return self.search_override
            name = urllib.parse.unquote(url[len(SEARCH_PREFIX):])
            return SEARCH_FIXTURE if name == "トリスカード" else b'"none"'
        item_id = int(url.split("item_id=")[1].split("&")[0])
        self.calls.append(item_id)
        o = self.overrides.get(item_id)
        if isinstance(o, Exception):
            raise o
        if o is not None:
            return o if isinstance(o, bytes) else json.dumps(o).encode()
        if item_id == TRIS_CARD_ID:
            return json.dumps(self.card_trades).encode()
        return (FIXTURES / f"item_{item_id}.json").read_bytes()


def seed_trade(conn, item_id, log_date):
    raw = dict(fixture_rows(item_id)[0], log_date=log_date)
    insert_trades(conn, assign_trade_keys([normalize_trade(raw, item_id)]), "2026-11-01T00:00:00")


def close_rotracker_logging():
    """Remove and close the handlers setup_logging attached (Windows cannot delete an open log file)."""
    log = logging.getLogger("rotracker")
    for h in list(log.handlers):
        log.removeHandler(h)
        h.close()
