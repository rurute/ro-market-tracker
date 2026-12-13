import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from rotracker.api import FetchError
from rotracker.cards import (
    card_market_price, price_pending_cards, resolve_card_id, search_card_id,
)
from rotracker.db import connect, insert_trades
from rotracker.normalize import assign_trade_keys, normalize_trade

FIXTURES = Path(__file__).parent / "fixtures"
SEARCH = (FIXTURES / "search_name_tris_card.json").read_bytes()
NOW = "2026-12-13T12:00:00"
SEARCH_PREFIX = "https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name="


def card_trade(date, price):
    return {"world_id": "15", "item_name": "c", "make_flag": "0", "price": price, "item_count": "1",
            "card_flag": "0", "card1": None, "card2": None, "card3": None, "card4": None,
            "refining_level": "0", "log_date": date + ".000", "mapname": "m", "GradeLevel": "0",
            "world": "Noatun"}


class FakeGet:
    """Search URLs answer by card name, trade-log URLs by item id."""

    def __init__(self, search=None, trades=None):
        self.search = search or {}
        self.trades = trades or {}
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        if url.startswith(SEARCH_PREFIX):
            name = urllib.parse.unquote(url[len(SEARCH_PREFIX):])
            v = self.search.get(name, b'"none"')
        else:
            item_id = int(url.split("item_id=")[1].split("&")[0])
            v = self.trades.get(item_id, b'"none"')
        if isinstance(v, Exception):
            raise v
        return v if isinstance(v, bytes) else json.dumps(v).encode()

    def count(self, kind):
        return sum(1 for u in self.urls if u.startswith(SEARCH_PREFIX) == (kind == "search"))


def equip_row(price=1000, **cards):
    row = card_trade("2026-12-12 10:00:00", price)
    row["refining_level"] = "7"
    row.update(cards)
    return row


class CardsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = connect(Path(self._tmp.name) / "market.db")
        self.sleeps = []

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def add(self, *rows):
        trades = [normalize_trade(r, 470469) for r in rows]
        insert_trades(self.conn, assign_trade_keys(trades), NOW)

    def price(self, get):
        return price_pending_cards(self.conn, NOW, get=get, sleep=self.sleeps.append)

    def statuses(self):
        return [tuple(r) for r in self.conn.execute(
            "SELECT card_status, card_value, adjusted_unit_price FROM trades ORDER BY id")]

    def test_search_exact_match(self):
        get = FakeGet(search={"トリスカード": SEARCH, "トリスカードの欠片": SEARCH, "トリス": SEARCH})
        sleep = lambda s: None
        self.assertEqual(search_card_id("トリスカード", get, sleep), 300585)
        self.assertEqual(search_card_id("トリスカードの欠片", get, sleep), 1001837)
        self.assertIsNone(search_card_id("トリス", get, sleep))

    def test_search_prefers_make_flag_zero(self):
        data = [{"item_id": "1", "item_name": "Xカード", "make_flag": "1"},
                {"item_id": "2", "item_name": "Xカード", "make_flag": "0"}]
        self.assertEqual(search_card_id("Xカード", FakeGet(search={"Xカード": data}), lambda s: None), 2)

    def test_search_url_encodes_name(self):
        get = FakeGet()
        search_card_id("[LoVA] 真化キマカード", get, lambda s: None)
        self.assertEqual(get.urls[0], "https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name="
                         + urllib.parse.quote("[LoVA] 真化キマカード", safe=""))

    def test_resolve_caches_not_found_but_not_errors(self):
        get = FakeGet()
        self.assertIsNone(resolve_card_id(self.conn, "Zカード", NOW, get, lambda s: None))
        self.assertIsNone(resolve_card_id(self.conn, "Zカード", NOW, get, lambda s: None))
        self.assertEqual(get.count("search"), 1)
        bad = FakeGet(search={"Yカード": b"<html>"})
        with self.assertRaises(FetchError):
            resolve_card_id(self.conn, "Yカード", NOW, bad, lambda s: None)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM card_items WHERE name='Yカード'").fetchone()[0], 0)

    def test_card_price_7day_median_and_fallback(self):
        get = FakeGet(trades={1: [card_trade("2026-12-12 12:00:00", 100), card_trade("2026-12-11 12:00:00", 300),
                                  card_trade("2026-12-10 12:00:00", 200), card_trade("2026-12-03 12:00:00", 1000)],
                              2: [card_trade("2026-12-03 12:00:00", 100), card_trade("2026-12-01 12:00:00", 300)]})
        self.assertEqual(card_market_price(1, NOW, get, lambda s: None), 200)
        self.assertEqual(card_market_price(2, NOW, get, lambda s: None), 200)
        self.assertIsNone(card_market_price(3, NOW, get, lambda s: None))

    def test_price_ok_two_same_cards(self):
        self.add(equip_row(1000, card1="トリスカード", card2="トリスカード"))
        get = FakeGet(search={"トリスカード": SEARCH}, trades={300585: [card_trade("2026-12-12 10:00:00", 100)]})
        self.price(get)
        self.assertEqual(self.statuses(), [("ok", 200.0, 800.0)])

    def test_not_found_and_no_trades(self):
        self.add(equip_row(card1="Zカード"), equip_row(card1="トリスカード"))
        get = FakeGet(search={"トリスカード": SEARCH})
        self.price(get)
        self.assertEqual(self.statuses(), [("not_found", None, None), ("no_trades", None, None)])

    def test_fetch_failed_then_retried(self):
        self.add(equip_row(card1="トリスカード"))
        result = self.price(FakeGet(search={"トリスカード": b"<html>"}))
        self.assertEqual(self.statuses(), [("fetch_failed", None, None)])
        self.assertEqual(result["fetch_failed"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM card_items").fetchone()[0], 0)
        self.price(FakeGet(search={"トリスカード": SEARCH}, trades={300585: [card_trade("2026-12-12 10:00:00", 100)]}))
        self.assertEqual(self.statuses(), [("ok", 100.0, 900.0)])

    def test_invalid_when_card_exceeds_price(self):
        self.add(equip_row(100, card1="トリスカード"))
        self.price(FakeGet(search={"トリスカード": SEARCH}, trades={300585: [card_trade("2026-12-12 10:00:00", 500)]}))
        self.assertEqual(self.statuses(), [("invalid", None, None)])

    def test_mixed_status_precedence(self):
        self.add(equip_row(card1="Zカード", card2="トリスカード"),
                 equip_row(card1="Zカード", card2="Wカード"))
        get = FakeGet(search={"トリスカード": b"<html>", "Wカード": [{"item_id": "9", "item_name": "Wカード", "make_flag": "0"}]})
        self.price(get)
        self.assertEqual([s[0] for s in self.statuses()], ["fetch_failed", "not_found"])

    def test_card_fetched_once_per_run(self):
        self.add(*[equip_row(1000 + i, card1="トリスカード") for i in range(3)])
        get = FakeGet(search={"トリスカード": SEARCH}, trades={300585: [card_trade("2026-12-12 10:00:00", 100)]})
        result = self.price(get)
        self.assertEqual(get.count("trades"), 1)
        self.assertEqual((result["lookups"], result["checked"], result["searches"]), (1, 3, 1))
        self.conn.execute("UPDATE trades SET card_status = 'pending'")
        self.conn.commit()
        get2 = FakeGet(trades={300585: [card_trade("2026-12-12 10:00:00", 100)]})
        result = self.price(get2)
        self.assertEqual((get2.count("search"), result["searches"]), (0, 0))

    def test_lookup_count_two_distinct_cards(self):
        self.add(equip_row(1000, card1="トリスカード", card2="Wカード"))
        get = FakeGet(search={"トリスカード": SEARCH, "Wカード": [{"item_id": "9", "item_name": "Wカード", "make_flag": "0"}]},
                      trades={300585: [card_trade("2026-12-12 10:00:00", 100)],
                              9: [card_trade("2026-12-12 10:00:00", 50)]})
        result = self.price(get)
        self.assertEqual((result["lookups"], result["checked"]), (2, 1))
        self.assertEqual(self.statuses(), [("ok", 150.0, 850.0)])

    def test_settled_rows_not_rechecked(self):
        self.add(equip_row(card1="Zカード"), equip_row(card1="トリスカード"))
        self.price(FakeGet(search={"トリスカード": SEARCH}, trades={300585: [card_trade("2026-12-12 10:00:00", 100)]}))
        get = FakeGet()
        result = self.price(get)
        self.assertEqual(get.urls, [])
        self.assertEqual(result["checked"], 0)

    def test_sleep_before_each_request(self):
        self.add(equip_row(card1="トリスカード"))
        get = FakeGet(search={"トリスカード": SEARCH}, trades={300585: [card_trade("2026-12-12 10:00:00", 100)]})
        self.price(get)
        self.assertEqual(self.sleeps, [2.0, 2.0])
        self.assertEqual(len(get.urls), 2)

    def test_gate_replaces_sleep_and_busy_means_fetch_failed(self):
        self.add(equip_row(card1="トリスカード"))
        get = FakeGet(search={"トリスカード": SEARCH}, trades={300585: [card_trade("2026-12-12 10:00:00", 100)]})
        gated = []

        def gate(fn, *args):
            gated.append(fn.__name__)
            return fn(*args)

        price_pending_cards(self.conn, NOW, get=get, sleep=self.sleeps.append, gate=gate)
        self.assertEqual(gated, ["resolve_card_id", "card_market_price"])
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.statuses(), [("ok", 100.0, 900.0)])
        self.conn.execute("UPDATE trades SET card_status = 'pending'")
        self.conn.execute("DELETE FROM card_items")
        self.conn.commit()

        def busy(fn, *args):
            raise FetchError("slot busy")

        result = price_pending_cards(self.conn, NOW, get=get, sleep=self.sleeps.append, gate=busy)
        self.assertEqual(result["fetch_failed"], 1)
        self.assertEqual(self.statuses(), [("fetch_failed", None, None)])

    def test_rows_without_cards_untouched(self):
        self.add(equip_row(card3="豪傑"))
        get = FakeGet()
        self.price(get)
        self.assertEqual(self.statuses(), [("none", None, None)])
        self.assertEqual(get.urls, [])


if __name__ == "__main__":
    unittest.main()
