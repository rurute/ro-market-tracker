import unittest
from pathlib import Path

from rotracker.updater import (
    DEFAULT_URL, ENV_URL, parse_version, pick_release, setup_args,
    setup_name, update_source,
)

URL = "https://github.com/rurute/ro-market-tracker/releases/download/v0.2.0/x.exe"


def REL(tag, digest=None, name=None, html="https://github.com/rurute/ro-market-tracker/releases/tag/x",
        url=URL):
    ver = tag[1:] if tag.startswith("v") else tag
    asset = {"name": name or setup_name(ver), "browser_download_url": url}
    if digest is not None:
        asset["digest"] = digest
    return {"tag_name": tag, "html_url": html, "assets": [asset]}


class UpdaterTest(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(parse_version("v0.10.0"), (0, 10, 0))
        self.assertGreater(parse_version("v0.10.0"), parse_version("0.9.0"))
        for bad in ("v1.0.0-beta", "1.0", "latest", "vv1.0.0", "", " 1.0.0"):
            self.assertIsNone(parse_version(bad))

    def test_pick_release_newer_with_setup(self):
        r = pick_release(REL("v0.2.0", digest="sha256:" + "ab" * 32), "0.1.0", False)
        self.assertEqual((r.version, r.sha256, r.setup_url), ("0.2.0", "ab" * 32, URL))

    def test_pick_release_uppercase_digest_lowercased(self):
        r = pick_release(REL("v0.2.0", digest="sha256:" + "AB" * 32), "0.1.0", False)
        self.assertEqual(r.sha256, "ab" * 32)

    def test_pick_release_bad_digest_is_notify_only(self):
        for d in ("sha256:" + "ab" * 31, "sha256:" + "zz" * 32, "md5:" + "ab" * 32,
                  "sha256:" + "ab" * 33):
            r = pick_release(REL("v0.2.0", digest=d), "0.1.0", False)
            self.assertIsNone(r.setup_url)
            self.assertIsNone(r.sha256)

    def test_pick_release_same_or_older_is_none(self):
        for tag in ("v0.1.0", "v0.0.9"):
            self.assertIsNone(pick_release(REL(tag, digest="sha256:" + "ab" * 32), "0.1.0", False))

    def test_pick_release_without_digest_is_notify_only(self):
        for body in (REL("v0.2.0"),
                     REL("v0.2.0", digest="sha256:" + "ab" * 32, name="other.exe")):
            r = pick_release(body, "0.1.0", False)
            self.assertEqual(r.version, "0.2.0")
            self.assertIsNone(r.setup_url)
            self.assertIsNone(r.sha256)

    def test_pick_release_rejects_http_unless_allowed(self):
        body = REL("v0.2.0", digest="sha256:" + "ab" * 32, html="http://x/y")
        self.assertIsNone(pick_release(body, "0.1.0", False))
        self.assertIsNotNone(pick_release(body, "0.1.0", True))
        body = REL("v0.2.0", digest="sha256:" + "ab" * 32, url="http://x/a.exe")
        self.assertIsNone(pick_release(body, "0.1.0", False).setup_url)
        self.assertEqual(pick_release(body, "0.1.0", True).setup_url, "http://x/a.exe")

    def test_update_source(self):
        self.assertEqual(update_source({}), (DEFAULT_URL, False))
        u = "http://127.0.0.1:8000/latest.json"
        self.assertEqual(update_source({ENV_URL: u}), (u, True))
        self.assertEqual(update_source({ENV_URL: ""}), (DEFAULT_URL, False))

    def test_pick_release_garbage(self):
        for body in (None, [], {"tag_name": 5}, {}, {"tag_name": "v0.2.0", "html_url": "https://x",
                                                      "assets": "no"}):
            r = pick_release(body, "0.1.0", False)
            if body == {"tag_name": "v0.2.0", "html_url": "https://x", "assets": "no"}:
                self.assertIsNone(r.setup_url)
            else:
                self.assertIsNone(r)

    def test_setup_args(self):
        self.assertEqual(setup_args(False, True, Path("L")),
            ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=L", "/RELAUNCH=1"])
        self.assertEqual(setup_args(True, False, Path("L")),
            ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=L"])


if __name__ == "__main__":
    unittest.main()
