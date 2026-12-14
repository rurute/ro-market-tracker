import hashlib
import threading
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rotracker.updater import (
    DEFAULT_URL, ENV_URL, MAX_FAILURES, Updater, install_kind, parse_version,
    pick_release, setup_args, setup_name, update_source,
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


DATA = b"setup-bytes" * 1000


def sha(b):
    return "sha256:" + hashlib.sha256(b).hexdigest()


class FakeNet:
    def __init__(self, release=None, payload=b"", json_error=None, download_error=None):
        self.release = release
        self.payload = payload
        self.json_error = json_error
        self.download_error = download_error
        self.json_calls = 0
        self.download_calls = 0
        self.on_get_json = None

    def get_json(self, url):
        self.json_calls += 1
        if self.on_get_json:
            self.on_get_json()
        if self.json_error:
            raise self.json_error
        return self.release if self.release is not None else {
            "tag_name": "v0.1.0", "html_url": "https://x", "assets": []}

    def download(self, url, dest, progress):
        self.download_calls += 1
        with open(dest, "wb") as f:
            half = len(self.payload) // 2
            f.write(self.payload[:half])
            progress(half, len(self.payload))
            if self.download_error:
                raise self.download_error
            f.write(self.payload[half:])
            progress(len(self.payload), len(self.payload))


class UpdaterFlowTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "updates"
        self.logs = Path(self._tmp.name) / "logs"
        self.dir.mkdir()

    def make(self, kind="installed", current="0.1.0", **net):
        self.net = FakeNet(**net)
        return Updater(current=current, kind=kind, updates_dir=self.dir, log_dir=self.logs,
                       url="https://api/x", allow_http=False, get_json=self.net.get_json,
                       download=self.net.download, now=lambda: "2026-12-14T00:00:00")

    def ready(self, **kw):
        u = self.make(release=REL("v0.2.0", digest=sha(DATA)), payload=DATA, **kw)
        u.startup()
        u.check(manual=False)
        self.assertEqual(u.status()["status"], "ready")
        return u

    def test_check_downloads_and_becomes_ready(self):
        u = self.make(kind="installed", release=REL("v0.2.0", digest=sha(DATA)), payload=DATA)
        u.check(manual=False)
        st = u.status()
        self.assertEqual(st["status"], "ready")
        self.assertEqual((st["available"], st["current"], st["latest"]), (True, "0.1.0", "0.2.0"))
        self.assertIsNone(st["message"])
        self.assertTrue((self.dir / setup_name("0.2.0")).exists())
        self.assertFalse(list(self.dir.glob("*.part")))
        self.assertEqual(u.prepare_install(), self.dir / setup_name("0.2.0"))
        self.assertTrue(u.auto_install_allowed())
        self.assertEqual(u.log_path(), self.logs / "setup-0.2.0.log")
        self.assertFalse(u.allow_http)

    def test_check_failure_silent_when_auto(self):
        u = self.make(json_error=OSError("offline"))
        with self.assertLogs("rotracker", "WARNING"):
            u.check(manual=False)
        st = u.status()
        self.assertEqual(st["status"], "idle")
        self.assertIsNone(st["message"])

    def test_check_failure_shown_when_manual(self):
        u = self.make(json_error=OSError("offline"))
        with self.assertLogs("rotracker", "WARNING"):
            u.check(manual=True)
        st = u.status()
        self.assertEqual(st["status"], "error")
        self.assertIn("offline", st["message"])

    def test_up_to_date_manual_says_so(self):
        u = self.make()
        u.check(manual=True)
        st = u.status()
        self.assertEqual((st["status"], st["message"], st["latest"]), ("idle", "最新です", None))
        u.check(manual=False)
        self.assertIsNone(u.status()["message"])

    def test_zip_kind_notifies_without_download(self):
        u = self.make(kind="zip", release=REL("v0.2.0", digest=sha(DATA)), payload=DATA)
        u.check(manual=False)
        st = u.status()
        self.assertEqual(self.net.download_calls, 0)
        self.assertEqual(st["status"], "notify")
        self.assertEqual(st["latest"], "0.2.0")
        self.assertEqual(st["release_url"], "https://github.com/rurute/ro-market-tracker/releases/tag/x")
        self.assertFalse(u.auto_install_allowed())

    def test_installed_without_digest_notifies(self):
        u = self.make(release=REL("v0.2.0"), payload=DATA)
        u.check(manual=False)
        self.assertEqual(self.net.download_calls, 0)
        self.assertEqual(u.status()["status"], "notify")

    def test_download_error_removes_part(self):
        u = self.make(release=REL("v0.2.0", digest=sha(DATA)), payload=DATA,
                      download_error=OSError("cut"))
        with self.assertLogs("rotracker", "WARNING"):
            u.check(manual=False)
        self.assertEqual(u.status()["status"], "idle")
        self.assertIsNone(u.status()["message"])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_digest_mismatch_removes_file(self):
        u = self.make(release=REL("v0.2.0", digest=sha(b"other")), payload=DATA)
        with self.assertLogs("rotracker", "WARNING"):
            u.check(manual=True)
        st = u.status()
        self.assertEqual(st["status"], "error")
        self.assertTrue(st["message"])
        self.assertEqual(list(self.dir.iterdir()), [])
        with self.assertLogs("rotracker", "WARNING"):
            u.check(manual=False)
        self.assertEqual(u.status()["status"], "idle")

    def test_ready_skips_further_checks(self):
        u = self.ready()
        u.check(manual=True)
        self.assertEqual(self.net.json_calls, 1)
        self.assertEqual(u.status()["status"], "ready")
        u.mark_checking()
        self.assertEqual(u.status()["status"], "ready")

    def test_reuses_verified_download(self):
        (self.dir / setup_name("0.2.0")).write_bytes(DATA)
        u = self.make(release=REL("v0.2.0", digest=sha(DATA)), payload=DATA)
        u.check(manual=False)
        self.assertEqual(self.net.download_calls, 0)
        self.assertEqual(u.status()["status"], "ready")

    def test_reuse_with_wrong_hash_redownloads(self):
        (self.dir / setup_name("0.2.0")).write_bytes(b"broken")
        u = self.make(release=REL("v0.2.0", digest=sha(DATA)), payload=DATA)
        with self.assertLogs("rotracker", "WARNING"):
            u.check(manual=False)
        self.assertEqual(self.net.download_calls, 1)
        self.assertEqual(u.status()["status"], "ready")
        self.assertEqual((self.dir / setup_name("0.2.0")).read_bytes(), DATA)

    def test_startup_cleans_old_and_part(self):
        for n in (setup_name("0.1.0"), setup_name("0.0.9"), setup_name("0.2.0"),
                  setup_name("0.2.0") + ".part", "notes.txt"):
            (self.dir / n).write_bytes(b"x")
        self.make().startup()
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         sorted([setup_name("0.2.0"), "notes.txt"]))

    def test_startup_cleanup_ignores_locked_file(self):
        for n in (setup_name("0.1.0"), "a.part"):
            (self.dir / n).write_bytes(b"x")
        real = Path.unlink

        def unlink(p, *a, **kw):
            if p.name == setup_name("0.1.0"):
                raise PermissionError("in use")
            return real(p, *a, **kw)

        with mock.patch.object(Path, "unlink", unlink), self.assertLogs("rotracker", "WARNING"):
            self.make().startup()
        self.assertEqual([p.name for p in self.dir.iterdir()], [setup_name("0.1.0")])

    def test_attempt_failed_is_reported_and_counted(self):
        u = self.ready()
        u.record_attempt(u.log_path())
        with self.assertLogs("rotracker", "WARNING"):
            u2 = self.ready()
        data = json.loads((self.dir / "attempt.json").read_text(encoding="utf-8"))
        self.assertEqual((data["version"], data["failures"], data["pending"]), ("0.2.0", 1, False))
        st = u2.status()
        self.assertEqual(st["status"], "ready")
        self.assertEqual(st["message"],
                         f"v0.2.0 に更新できませんでした。ログ: {self.logs / 'setup-0.2.0.log'}")
        self.assertTrue(u2.auto_install_allowed())
        # before any check, the failure alone is an error
        u3 = self.make()
        u3.startup()
        self.assertEqual(u3.status()["status"], "error")
        self.assertIn("v0.2.0 に更新できませんでした", u3.status()["message"])

    def test_failure_hidden_once_a_newer_release_is_found(self):
        # v0.2.0 failed; then v0.3.0 is published: the old failure no longer matters
        u = self.ready()
        u.record_attempt(u.log_path())
        u2 = self.make(release=REL("v0.3.0", digest=sha(DATA)), payload=DATA)
        with self.assertLogs("rotracker", "WARNING"):
            u2.startup()
        self.assertIn("v0.2.0 に更新できませんでした", u2.status()["message"])  # before the check
        u2.check(manual=False)
        st = u2.status()
        self.assertEqual((st["status"], st["latest"]), ("ready", "0.3.0"))
        self.assertIsNone(st["message"])
        self.assertTrue(u2.auto_install_allowed())

    def test_attempt_succeeded_is_removed(self):
        u = self.ready()
        u.record_attempt(u.log_path())
        u2 = self.make(current="0.2.0")
        u2.startup()
        self.assertFalse((self.dir / "attempt.json").exists())
        self.assertEqual(u2.status()["status"], "idle")
        self.assertIsNone(u2.status()["message"])

    def test_corrupt_attempt_is_removed(self):
        (self.dir / "attempt.json").write_text("{broken", encoding="utf-8")
        u = self.make()
        with self.assertLogs("rotracker", "WARNING"):
            u.startup()
        self.assertFalse((self.dir / "attempt.json").exists())
        self.assertEqual(u.status()["status"], "idle")

    def test_unreadable_attempt_is_kept(self):
        u = self.ready()
        u.record_attempt(u.log_path())
        with self.assertLogs("rotracker", "WARNING"):
            u = self.ready()  # failures: 1
        u.record_attempt(u.log_path())
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("locked")), \
                self.assertLogs("rotracker", "WARNING"):
            self.make().startup()
        self.assertTrue((self.dir / "attempt.json").exists())
        with self.assertLogs("rotracker", "WARNING"):
            self.ready()
        data = json.loads((self.dir / "attempt.json").read_text(encoding="utf-8"))
        self.assertEqual((data["failures"], data["pending"]), (2, False))

    def test_auto_install_stops_after_three_failures(self):
        u = self.ready()
        for _ in range(MAX_FAILURES):
            u.record_attempt(u.log_path())
            with self.assertLogs("rotracker", "WARNING"):
                u = self.ready()
        self.assertEqual(u.status()["status"], "ready")
        self.assertFalse(u.auto_install_allowed())
        self.assertIn("v0.2.0 に更新できませんでした", u.status()["message"])

    def test_prepare_install_rechecks_hash(self):
        u = self.ready()
        (self.dir / setup_name("0.2.0")).write_bytes(b"tampered")
        with self.assertLogs("rotracker", "WARNING"):
            r = u.prepare_install()
        self.assertIsInstance(r, str)
        self.assertFalse((self.dir / setup_name("0.2.0")).exists())
        self.assertEqual(u.status()["status"], "idle")
        self.assertIsInstance(self.make().prepare_install(), str)

    def test_cancel_attempt_not_counted(self):
        u = self.ready()
        u.record_attempt(u.log_path())
        u.cancel_attempt()
        u2 = self.ready()
        data = json.loads((self.dir / "attempt.json").read_text(encoding="utf-8"))
        self.assertEqual(data["failures"], 0)
        self.assertIsNone(u2.status()["message"])

    def test_check_sets_checking_synchronously(self):
        u = self.make()
        seen = []
        self.net.on_get_json = lambda: seen.append(u.status()["status"])
        u.check(manual=False)
        self.assertEqual(seen, ["checking"])
        u2 = self.make()
        u2.mark_checking()
        self.assertEqual(u2.status()["status"], "checking")

    def test_progress_percent(self):
        u = self.make(release=REL("v0.2.0", digest=sha(DATA)), payload=DATA)
        seen = []
        orig = self.net.download

        def download(url, dest, progress):
            def p(done, total):
                progress(done, total)
                seen.append((u.status()["status"], u.status()["percent"]))
            orig(url, dest, p)

        u._download = download
        u.check(manual=False)
        self.assertEqual(seen, [("downloading", 50), ("downloading", 100)])

    def test_mark_checking_keeps_running_download(self):
        u = self.make(release=REL("v0.2.0", digest=sha(DATA)), payload=DATA)
        started, release = threading.Event(), threading.Event()
        orig = self.net.download

        def download(url, dest, progress):
            progress(len(DATA) // 2, len(DATA))
            started.set()
            release.wait(5)
            orig(url, dest, progress)

        u._download = download
        t = threading.Thread(target=u.check, args=(False,))
        t.start()
        self.assertTrue(started.wait(5))
        u.mark_checking()
        u.check(manual=True)          # busy: returns at once
        st = u.status()
        self.assertEqual((st["status"], st["percent"]), ("downloading", 50))
        release.set()
        t.join(5)
        self.assertEqual(u.status()["status"], "ready")

    def test_second_check_while_running_is_skipped(self):
        u = self.make()
        inside, release = threading.Event(), threading.Event()

        def block():
            inside.set()
            release.wait(5)

        self.net.on_get_json = block
        t = threading.Thread(target=u.check, args=(False,))
        t.start()
        self.assertTrue(inside.wait(5))
        u.check(manual=True)
        self.assertEqual(self.net.json_calls, 1)
        release.set()
        t.join(5)
        self.assertEqual(self.net.json_calls, 1)

    def test_install_kind(self):
        exe = Path(self._tmp.name) / "ROMarketTracker.exe"
        self.assertEqual(install_kind(exe), "zip")
        (Path(self._tmp.name) / "unins000.exe").write_bytes(b"")
        self.assertEqual(install_kind(exe), "installed")


if __name__ == "__main__":
    unittest.main()
