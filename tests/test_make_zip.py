import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "make_zip", Path(__file__).resolve().parent.parent / "packaging" / "make_zip.py")
make_zip = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(make_zip)


class MakeZipTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        app = self.root / "ROMarketTracker"
        (app / "_internal" / "sub").mkdir(parents=True)
        (app / "ROMarketTracker.exe").write_bytes(b"MZ")
        (app / "はじめに.txt").write_text("こんにちは", encoding="utf-8")
        (app / "_internal" / "sub" / "a.dll").write_bytes(b"x" * 10)
        (app / "LICENSES").mkdir()
        self.app = app

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_top_folder_and_all_files(self):
        out = self.root / "out.zip"
        self.assertEqual(make_zip.make_zip(self.app, out), 3)
        with zipfile.ZipFile(out) as zf:
            self.assertEqual(sorted(zf.namelist()), [
                "ROMarketTracker/ROMarketTracker.exe",
                "ROMarketTracker/_internal/sub/a.dll",
                "ROMarketTracker/はじめに.txt",
            ])
            self.assertEqual(zf.read("ROMarketTracker/はじめに.txt").decode("utf-8"), "こんにちは")

    def test_japanese_name_is_flagged_utf8(self):
        out = self.root / "out.zip"
        make_zip.make_zip(self.app, out)
        with zipfile.ZipFile(out) as zf:
            info = zf.getinfo("ROMarketTracker/はじめに.txt")
            self.assertTrue(info.flag_bits & 0x800)

    def test_replaces_existing_zip_and_leaves_no_tmp(self):
        out = self.root / "out.zip"
        out.write_bytes(b"old")
        make_zip.make_zip(self.app, out)
        self.assertTrue(zipfile.is_zipfile(out))
        self.assertEqual([p.name for p in self.root.glob("*.tmp")], [])

    def test_zip_inside_the_folder_is_refused(self):
        with self.assertRaises(SystemExit):
            make_zip.make_zip(self.app, self.app / "out.zip")
        self.assertFalse((self.app / "out.zip.tmp").exists())

    def test_missing_folder_exits(self):
        with self.assertRaises(SystemExit):
            make_zip.make_zip(self.root / "nope", self.root / "out.zip")


if __name__ == "__main__":
    unittest.main()
