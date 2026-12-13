import unittest
import urllib.error
from pathlib import Path

from rotracker.api import FetchError, fetch_trades

FIXTURES = Path(__file__).parent / "fixtures"


class FakeGet:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.sleeps = []

    def sleep(self, s):
        self.sleeps.append(s)

    def test_returns_list(self):
        get = FakeGet((FIXTURES / "item_25865.json").read_bytes())
        rows = fetch_trades(25865, get=get, sleep=self.sleep)
        self.assertEqual(len(rows), 1000)
        self.assertEqual(
            get.urls,
            ["https://rotool.gungho.jp/item_trade_log_filtered_search/?item_id=25865&make_flag=0"],
        )
        self.assertEqual(self.sleeps, [])

    def test_none_is_empty(self):
        get = FakeGet((FIXTURES / "none.json").read_bytes())
        self.assertEqual(fetch_trades(1, get=get, sleep=self.sleep), [])

    def test_retry_then_success(self):
        get = FakeGet(urllib.error.URLError("down"), b'[{"a": 1}]')
        self.assertEqual(fetch_trades(1, get=get, sleep=self.sleep), [{"a": 1}])
        self.assertEqual(self.sleeps, [5])

    def test_html_response_fails(self):
        html = b"<!DOCTYPE html><html><body>maintenance</body></html>"
        get = FakeGet(html, html)
        with self.assertRaises(FetchError):
            fetch_trades(1, get=get, sleep=self.sleep)
        self.assertEqual(len(get.urls), 2)

    def test_non_list_json_fails(self):
        get = FakeGet(b'{"a":1}', b'{"a":1}')
        with self.assertRaises(FetchError):
            fetch_trades(1, get=get, sleep=self.sleep)

    def test_error_message_has_cause(self):
        get = FakeGet(urllib.error.URLError("first"), urllib.error.URLError("second-cause"))
        with self.assertRaises(FetchError) as cm:
            fetch_trades(1, get=get, sleep=self.sleep)
        self.assertIn("second-cause", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
