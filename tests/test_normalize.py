import json
import unittest
from pathlib import Path

from rotracker.normalize import (
    BadTradeRow,
    assign_trade_keys,
    is_card_name,
    normalize_trade,
    parse_log_date,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def sample_row(**over):
    row = {
        "world_id": "15", "item_name": "時間の宝石", "make_flag": "0", "price": 12600000,
        "item_count": "20", "card_flag": "0", "card1": None, "card2": None, "card3": None,
        "card4": None, "refining_level": "0", "attribute_stone": False, "star_piece": False,
        "log_date": "2026-12-13 10:55:39.000", "mapname": "プロンテラ市場",
        "RandOption1": None, "RandOption2": None, "RandOption3": None, "RandOption4": None,
        "RandOption5": None, "GradeLevel": "0", "world": "Noatun", "card_detail": False,
        "RandOption_detail": False,
    }
    row.update(over)
    return row


class NormalizeTest(unittest.TestCase):
    def test_fixture_rows_normalize(self):
        rows = load("item_25865.json")
        trades = [normalize_trade(r, 25865) for r in rows]
        self.assertEqual(len(trades), 1000)
        t = trades[0]
        self.assertEqual(t.log_date, "2026-12-13T10:55:39")
        self.assertEqual(t.price_total, 12600000)
        self.assertEqual(t.item_count, 20)
        self.assertEqual(t.unit_price, 630000.0)
        self.assertEqual(t.world, "Noatun")
        self.assertEqual(t.item_id, 25865)

    def test_card_names_kept(self):
        trades = [normalize_trade(r, 470469) for r in load("item_470469.json")]
        self.assertTrue(any(
            t.card3 == "極限の魔力" and t.refining_level == 7 and t.card_flag == 1 for t in trades
        ))

    def test_price_str_and_int_same_key(self):
        a = assign_trade_keys([normalize_trade(sample_row(price=12600000), 25865)])
        b = assign_trade_keys([normalize_trade(sample_row(price="12600000"), 25865)])
        self.assertEqual(a[0][0], b[0][0])

    def test_display_names_not_in_key(self):
        a = assign_trade_keys([normalize_trade(sample_row(), 25865)])
        b = assign_trade_keys([normalize_trade(
            sample_row(item_name="別名", world="Breidablik", mapname="ゲフェン"), 25865)])
        self.assertEqual(a[0][0], b[0][0])

    def test_key_changes_with_trade_fields(self):
        a = assign_trade_keys([normalize_trade(sample_row(), 25865)])
        b = assign_trade_keys([normalize_trade(sample_row(price=12600001), 25865)])
        self.assertNotEqual(a[0][0], b[0][0])

    def test_identical_rows_numbered(self):
        t = normalize_trade(sample_row(), 25865)
        keyed = assign_trade_keys([t, t, t])
        keys = [k for k, _ in keyed]
        self.assertEqual([k.rsplit(":", 1)[1] for k in keys], ["0", "1", "2"])
        self.assertEqual(len({k.rsplit(":", 1)[0] for k in keys}), 1)
        self.assertEqual(len(keys[0].rsplit(":", 1)[0]), 64)

    def test_bad_rows(self):
        no_date = sample_row()
        del no_date["log_date"]
        for row in (no_date, sample_row(item_count="0"), sample_row(price="abc"),
                    sample_row(log_date="2026/12/13")):
            with self.subTest(row=row):
                with self.assertRaises(BadTradeRow):
                    normalize_trade(row, 25865)

    def test_non_string_option(self):
        t = normalize_trade(sample_row(RandOption1={"b": 1, "a": 2}), 25865)
        self.assertEqual(t.rand_option1, '{"a": 2, "b": 1}')

    def test_parse_log_date(self):
        self.assertEqual(parse_log_date("2026-11-29 01:13:43.000"), "2026-11-29T01:13:43")
        self.assertEqual(parse_log_date("2026-11-29 01:13:43"), "2026-11-29T01:13:43")
        self.assertIsNone(parse_log_date("2026/11/29"))
        self.assertIsNone(parse_log_date(None))


if __name__ == "__main__":
    unittest.main()


class CardClassifyTest(unittest.TestCase):
    def test_is_card_name(self):
        for n in ["トリスカード", "[LoVA] 真化キマカード"]:
            self.assertTrue(is_card_name(n), n)
        for n in ["豪傑", "Def100%無視", "", None]:
            self.assertFalse(is_card_name(n), n)

    def test_has_card_and_enchant(self):
        t = normalize_trade(sample_row(card3="極限の魔力"), 1)
        self.assertEqual((t.has_card, t.has_enchant), (0, 1))
        t = normalize_trade(sample_row(card1="トリスカード", card4="豪傑"), 1)
        self.assertEqual((t.has_card, t.has_enchant), (1, 1))
        t = normalize_trade(sample_row(), 1)
        self.assertEqual((t.has_card, t.has_enchant), (0, 0))

    def test_key_unchanged_by_new_fields(self):
        key = assign_trade_keys([normalize_trade(sample_row(), 25865)])[0][0]
        self.assertEqual(key, "d1faea1823daf91846c6b3971b933ceca289e470f7b82f97eb7b023c7483fd71:0")
