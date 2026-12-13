import itertools
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from rotracker import registrations as R
from rotracker.registrations import FakeBackend, Wanted
from rotracker.settings import MODES, SettingsStore

EXE = r"C:\Users\太郎\R&O Tracker\ROMarketTracker.exe"
NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
WRITES = {"create_task", "delete_task", "set_run", "delete_run", "store"}


def writes(b):
    return [c for c in b.calls if c in WRITES]


class RecordingStore:
    def __init__(self, store, calls, fail=False):
        self.store, self.calls, self.fail = store, calls, fail

    def update(self, **changes):
        self.calls.append("store")
        if self.fail:
            raise OSError("disk full")
        return self.store.update(**changes)


class TaskXmlTests(unittest.TestCase):
    def test_task_xml_escapes_and_settings(self):
        start = datetime(2026, 12, 13, 12, 1, 0, 123456)
        root = ET.fromstring(R.task_xml(EXE, start))

        def text(path):
            return root.find(path, NS).text

        self.assertEqual(text(".//t:Exec/t:Command"), EXE)
        self.assertEqual(text(".//t:Exec/t:Arguments"), "fetch")
        self.assertEqual(text(".//t:StartWhenAvailable"), "true")
        self.assertEqual(text(".//t:MultipleInstancesPolicy"), "IgnoreNew")
        self.assertEqual(text(".//t:ExecutionTimeLimit"), "PT30M")
        self.assertEqual(text(".//t:Interval"), "PT1H")
        self.assertEqual(text(".//t:DisallowStartIfOnBatteries"), "false")
        self.assertEqual(text(".//t:StopIfGoingOnBatteries"), "false")
        self.assertEqual(text(".//t:LogonType"), "InteractiveToken")
        self.assertEqual(text(".//t:RunLevel"), "LeastPrivilege")
        self.assertEqual(text(".//t:StartBoundary"), "2026-12-13T12:01:00")

    def test_parse_task_command_round_trip(self):
        xml = R.task_xml(EXE, datetime(2026, 12, 13, 12, 1))
        declared = '<?xml version="1.0" encoding="UTF-16"?>\n' + xml
        self.assertEqual(R.parse_task_command(declared), EXE)
        self.assertIsNone(
            R.parse_task_command(
                '<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"><Actions/></Task>'
            )
        )

    def test_run_command_quotes(self):
        self.assertEqual(R.run_command(EXE), f'"{EXE}" --minimized')


class WantedTests(unittest.TestCase):
    def test_wanted_table(self):
        for mode, auto in itertools.product(MODES, (False, True)):
            expected = {
                "tray": Wanted(False, auto),
                "scheduler": Wanted(True, False),
                "manual": Wanted(False, False),
            }[mode]
            self.assertEqual(R.wanted(mode, auto), expected)

    def test_same_exe_case_and_slashes(self):
        self.assertTrue(R.same_exe("C:/A/b.exe", r"c:\a\B.EXE"))
        self.assertFalse(R.same_exe("wsl.exe", EXE))


class ReconcileTests(unittest.TestCase):
    def test_reconcile_replaces_wsl_task_in_scheduler(self):
        b = FakeBackend(task="wsl.exe")
        self.assertEqual(R.reconcile(b, "scheduler", False, EXE), [])
        self.assertIn("create_task", b.calls)
        self.assertTrue(R.same_exe(b.task, EXE))

    def test_reconcile_removes_wsl_task_in_tray(self):
        b = FakeBackend(task="wsl.exe")
        R.reconcile(b, "tray", False, EXE)
        self.assertIn("delete_task", b.calls)
        self.assertIsNone(b.task)

    def test_reconcile_fixes_moved_exe_run_value(self):
        b = FakeBackend(run='"C:\\old\\ROMarketTracker.exe" --minimized')
        R.reconcile(b, "tray", True, EXE)
        self.assertEqual(b.run, R.run_command(EXE))

    def test_reconcile_noop_when_matching(self):
        b = FakeBackend(task=EXE)
        self.assertEqual(R.reconcile(b, "scheduler", False, EXE), [])
        self.assertEqual(writes(b), [])
        b = FakeBackend(run=R.run_command(EXE))
        self.assertEqual(R.reconcile(b, "tray", True, EXE), [])
        self.assertEqual(writes(b), [])

    def test_reconcile_reports_failure(self):
        b = FakeBackend(task="wsl.exe", fail={"delete_task"})
        warnings = R.reconcile(b, "tray", False, EXE)
        self.assertEqual(len(warnings), 1)
        self.assertTrue(warnings[0].startswith("前の設定の登録を消せませんでした（次に開いたときにもう一度消します）: "))

    def test_reconcile_register_failure_message(self):
        b = FakeBackend(fail={"create_task"})
        warnings = R.reconcile(b, "scheduler", False, EXE)
        self.assertEqual(len(warnings), 1)
        self.assertTrue(warnings[0].startswith("定期取得の登録を直せませんでした: "))

    def test_reconcile_survives_oserror(self):
        class Boom(FakeBackend):
            def create_task(self, exe):
                raise OSError("no temp dir")

        warnings = R.reconcile(Boom(), "scheduler", False, EXE)
        self.assertEqual(len(warnings), 1)
        self.assertIn("no temp dir", warnings[0])


class SwitchTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.store = SettingsStore(Path(d.name) / "settings.json")

    def test_switch_order(self):
        self.store.update(mode="tray", autostart=True)
        b = FakeBackend(run=R.run_command(EXE))
        rec = RecordingStore(self.store, b.calls)
        res = R.switch(b, rec, "scheduler", False, EXE)
        self.assertTrue(res.ok)
        self.assertEqual(writes(b), ["create_task", "store", "delete_run"])
        self.assertEqual(self.store.load().mode, "scheduler")
        self.assertIsNone(b.run)

    def test_switch_rollback_keeps_preexisting(self):
        b = FakeBackend(task=EXE)
        rec = RecordingStore(self.store, b.calls, fail=True)
        res = R.switch(b, rec, "scheduler", False, EXE)
        self.assertFalse(res.ok)
        self.assertNotIn("delete_task", b.calls)
        self.assertEqual(b.task, EXE)

    def test_switch_rollback_failure_reported(self):
        b = FakeBackend(fail={"delete_task"})
        rec = RecordingStore(self.store, b.calls, fail=True)
        res = R.switch(b, rec, "scheduler", False, EXE)
        self.assertFalse(res.ok)
        self.assertTrue(res.error.startswith("設定を変えられませんでした: "))
        self.assertEqual(len(res.warnings), 1)
        self.assertTrue(res.warnings[0].startswith("前の設定の登録を消せませんでした（次に開いたときにもう一度消します）: "))

    def test_switch_rolls_back_when_store_fails(self):
        b = FakeBackend()
        rec = RecordingStore(self.store, b.calls, fail=True)
        res = R.switch(b, rec, "scheduler", False, EXE)
        self.assertFalse(res.ok)
        self.assertIn("disk full", res.error)
        self.assertIn("delete_task", b.calls)
        self.assertIsNone(b.task)
        self.assertEqual(self.store.load().mode, "tray")

    def test_switch_cleanup_failure_is_warning(self):
        self.store.update(mode="scheduler")
        b = FakeBackend(task=EXE, fail={"delete_task"})
        res = R.switch(b, self.store, "manual", False, EXE)
        self.assertTrue(res.ok)
        self.assertEqual(len(res.warnings), 1)
        self.assertEqual(self.store.load().mode, "manual")

    def test_switch_registration_failure_rolls_back_others(self):
        # set_run succeeds, then the store fails: the run value is undone.
        b = FakeBackend()
        rec = RecordingStore(self.store, b.calls, fail=True)
        res = R.switch(b, rec, "tray", True, EXE)
        self.assertFalse(res.ok)
        self.assertIsNone(b.run)
        self.assertIsNone(b.task)
        self.assertEqual(self.store.load().mode, "tray")
        self.assertIn("delete_run", b.calls)

    def test_switch_second_registration_fails_undoes_first(self):
        b = FakeBackend(fail={"set_run"})
        # No mode wants both today; force it so the task is created, then set_run fails.
        orig = R.wanted
        R.wanted = lambda m, a: Wanted(True, True)
        self.addCleanup(setattr, R, "wanted", orig)
        res = R.switch(b, self.store, "scheduler", False, EXE)
        self.assertFalse(res.ok)
        self.assertIsNone(b.task)
        self.assertIsNone(b.run)

    def test_switch_rollback_deletes_stale_entry_without_restoring(self):
        b = FakeBackend(run=R.run_command(r"C:\old\ROMarketTracker.exe"))
        rec = RecordingStore(self.store, b.calls, fail=True)
        res = R.switch(b, rec, "tray", True, EXE)
        self.assertFalse(res.ok)
        self.assertIsNone(b.run)

    def test_switch_rollback_keeps_matching_run(self):
        b = FakeBackend(run=R.run_command(EXE))
        rec = RecordingStore(self.store, b.calls, fail=True)
        res = R.switch(b, rec, "tray", True, EXE)
        self.assertFalse(res.ok)
        self.assertEqual(b.run, R.run_command(EXE))
        self.assertNotIn("delete_run", b.calls)

    def test_switch_unknown_mode(self):
        with self.assertRaises(ValueError):
            R.switch(FakeBackend(), self.store, "bogus", False, EXE)


if __name__ == "__main__":
    unittest.main()
