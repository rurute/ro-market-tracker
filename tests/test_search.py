import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from rotracker.db import connect
from rotracker.search import Crowded, QueryTooShort, SearchFailed, normalize_query, search_items
from rotracker.slot import RequestSlot

NOW = "2026-12-13T12:00:00"
FAST = dict(lease=5, renew_every=1, gap=0.0, poll=0.01)


class Get:
    def __init__(self, body=None):
        self.body = body if body is not None else json.dumps([
            {"item_id": "1", "item_name": "スカイ", "make_flag": "0"},
            {"item_id": "2", "item_name": "スカイ作", "make_flag": "1"},
            {"item_id": 3, "item_name": "スカイ数", "make_flag": 0},
            {"item_id": "1", "item_name": "スカイ", "make_flag": "0"},
            {"item_id": "x", "item_name": "bad", "make_flag": "0"},
        ]).encode()
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "t.db"
        self.conn = connect(self.db)
        self.addCleanup(self.conn.close)

    def search(self, q, get, now=NOW, **kw):
        kw.setdefault("slot_kwargs", FAST)
        kw.setdefault("wait_max", 0.2)
        return search_items(self.conn, self.db, q, now=now, get=get, sleep=lambda s: None, **kw)

    def test_normalize(self):
        self.assertEqual(normalize_query("　ｽｶｲ "), "スカイ")

    def test_too_short(self):
        get = Get()
        with self.assertRaises(QueryTooShort):
            self.search(" ア ", get)
        self.assertEqual(get.calls, [])

    def test_filters_make_flag_and_dedupes(self):
        r = self.search("スカイ", Get())
        self.assertFalse(r["cached"])
        self.assertEqual([(c["item_id"], c["name"]) for c in r["candidates"]],
                         [(1, "スカイ"), (3, "スカイ数")])

    def test_cached_within_7_days_no_http(self):
        get = Get()
        self.search("スカイ", get)
        r = self.search("スカイ", get, now="2026-12-20T11:59:59")
        self.assertTrue(r["cached"])
        self.assertEqual(len(get.calls), 1)
        r = self.search("スカイ", get, now="2026-12-20T12:00:00")
        self.assertFalse(r["cached"])
        self.assertEqual(len(get.calls), 2)
        self.assertEqual(self.conn.execute("SELECT searched_at FROM search_cache").fetchall()[0][0],
                         "2026-12-20T12:00:00")

    def test_nfkc_shares_cache(self):
        get = Get()
        self.search("ｽｶｲ", get)
        self.assertTrue(self.search("スカイ", get)["cached"])
        self.assertTrue(self.search("　スカイ ", get)["cached"])
        self.assertEqual(len(get.calls), 1)
        self.assertIn("%E3%82%B9", get.calls[0])
        self.assertEqual(self.conn.execute("SELECT query FROM search_cache").fetchall()[0][0], "スカイ")

    def test_url_encodes_symbols(self):
        get = Get()
        self.search("A&B%?", get)
        self.assertTrue(get.calls[0].endswith("A%26B%25%3F"))

    def test_none_means_empty(self):
        get = Get(b'"none"')
        self.assertEqual(self.search("スカイ", get), {"candidates": [], "cached": False})
        self.assertEqual(self.search("スカイ", get), {"candidates": [], "cached": True})
        self.assertEqual(len(get.calls), 1)

    def test_failure_not_cached(self):
        with self.assertRaises(SearchFailed):
            self.search("スカイ", Get(urllib.error.URLError("down")))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM search_cache").fetchone()[0], 0)

    def test_crowded(self):
        holder = RequestSlot(self.db, "other", **FAST)
        self.assertTrue(holder.acquire(1))
        self.addCleanup(holder.release, False)
        get = Get()
        with self.assertRaises(Crowded):
            self.search("スカイ", get)
        self.assertEqual(get.calls, [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM search_cache").fetchone()[0], 0)

    def test_status_annotation(self):
        with self.conn:
            for i, st in ((1, "active"), (3, "removed")):
                self.conn.execute("INSERT INTO items (item_id, name, status, added_at) VALUES (?,?,?,?)",
                                  (i, "n", st, NOW))
            self.conn.execute("INSERT INTO items (item_id, name, status, added_at) VALUES (5,'n','paused',?)", (NOW,))
        body = json.dumps([{"item_id": str(i), "item_name": f"n{i}", "make_flag": "0"} for i in (1, 3, 5, 9)]).encode()
        r = self.search("スカイ", Get(body))
        self.assertEqual([c["status"] for c in r["candidates"]], ["active", "none", "paused", "none"])


if __name__ == "__main__":
    unittest.main()
