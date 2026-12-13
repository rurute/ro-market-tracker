"""Task Scheduler task and startup Run value: backends, reconcile and switch."""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from xml.sax.saxutils import escape

from .settings import MODES, SettingsStore

TASK_NAME = "RO market tracker"
RUN_VALUE = "ROMarketTracker"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"

MSG_SWITCH_FAILED = "設定を変えられませんでした: {}"
MSG_FIX_FAILED = "定期取得の登録を直せませんでした: {}"
MSG_CLEANUP_FAILED = "前の設定の登録を消せませんでした（次に開いたときにもう一度消します）: {}"


class RegistrationError(Exception):
    pass


def task_xml(exe: str, start: datetime) -> str:
    boundary = start.replace(microsecond=0).isoformat(timespec="seconds")
    return f"""<Task version="1.2" xmlns="{_NS}">
  <Triggers>
    <TimeTrigger>
      <Repetition>
        <Interval>PT1H</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>{boundary}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(exe)}</Command>
      <Arguments>fetch</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def run_command(exe: str) -> str:
    return f'"{exe}" --minimized'


_DECL = re.compile(r"^\s*<\?xml[^>]*\?>")


def parse_task_command(xml_text: str) -> str | None:
    text = _DECL.sub("", xml_text.lstrip("\ufeff"), count=1)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise RegistrationError(f"タスクの XML を読めません: {e}") from e
    node = root.find(f"{{{_NS}}}Actions/{{{_NS}}}Exec/{{{_NS}}}Command")
    if node is None or node.text is None:
        return None
    return node.text


class Backend(Protocol):
    def task_command(self) -> str | None: ...
    def create_task(self, exe: str) -> None: ...
    def delete_task(self) -> None: ...
    def run_value(self) -> str | None: ...
    def set_run(self, exe: str) -> None: ...
    def delete_run(self) -> None: ...


class OsBackend:
    """Real Windows backend (schtasks + winreg). Not used in tests."""

    @staticmethod
    def _decode(data: bytes) -> str:
        import ctypes

        cp = f"cp{ctypes.windll.kernel32.GetOEMCP()}"
        return data.decode(cp, errors="replace")

    def _schtasks(self, *args: str) -> tuple[int, str, str]:
        try:
            p = subprocess.run(
                ["schtasks", *args],
                creationflags=subprocess.CREATE_NO_WINDOW,
                capture_output=True,
            )
        except OSError as e:
            raise RegistrationError(f"schtasks を実行できません: {e}") from e
        return p.returncode, self._decode(p.stdout), self._decode(p.stderr)

    def task_command(self) -> str | None:
        code, out, err = self._schtasks("/Query", "/TN", TASK_NAME, "/XML")
        if code == 1:
            return None
        if code != 0:
            raise RegistrationError(f"schtasks /Query が失敗しました ({code}): {err.strip()}")
        return parse_task_command(out)

    def create_task(self, exe: str) -> None:
        xml = '<?xml version="1.0" encoding="UTF-16"?>\n' + task_xml(exe, datetime.now())
        try:
            fd, path = tempfile.mkstemp(suffix=".xml")
            with os.fdopen(fd, "wb") as f:
                f.write(xml.encode("utf-16"))  # UTF-16 LE with BOM
        except OSError as e:
            raise RegistrationError(f"タスクの一時ファイルを書けません: {e}") from e
        try:
            code, _out, err = self._schtasks("/Create", "/TN", TASK_NAME, "/XML", path, "/F")
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        if code != 0:
            raise RegistrationError(f"schtasks /Create が失敗しました ({code}): {err.strip()}")

    def delete_task(self) -> None:
        if self.task_command() is None:
            return
        code, _out, err = self._schtasks("/Delete", "/TN", TASK_NAME, "/F")
        if code != 0:
            raise RegistrationError(f"schtasks /Delete が失敗しました ({code}): {err.strip()}")

    def run_value(self) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                value, _type = winreg.QueryValueEx(k, RUN_VALUE)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise RegistrationError(str(e)) from e
        return value if isinstance(value, str) else None

    def set_run(self, exe: str) -> None:
        import winreg

        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, run_command(exe))
        except OSError as e:
            raise RegistrationError(str(e)) from e

    def delete_run(self) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, RUN_VALUE)
        except FileNotFoundError:
            return
        except OSError as e:
            raise RegistrationError(str(e)) from e


class FakeBackend:
    """In-memory backend for tests."""

    def __init__(self, task: str | None = None, run: str | None = None, fail: set[str] | None = None):
        self.task = task
        self.run = run
        self.fail: set[str] = set(fail) if fail else set()
        self.calls: list[str] = []

    def _enter(self, name: str) -> None:
        self.calls.append(name)
        if name in self.fail:
            raise RegistrationError(f"{name} failed")

    def task_command(self) -> str | None:
        self._enter("task_command")
        return self.task

    def create_task(self, exe: str) -> None:
        self._enter("create_task")
        self.task = exe

    def delete_task(self) -> None:
        self._enter("delete_task")
        self.task = None

    def run_value(self) -> str | None:
        self._enter("run_value")
        return self.run

    def set_run(self, exe: str) -> None:
        self._enter("set_run")
        self.run = run_command(exe)

    def delete_run(self) -> None:
        self._enter("delete_run")
        self.run = None


@dataclass(frozen=True)
class Wanted:
    task: bool
    run: bool


def wanted(mode: str, autostart: bool) -> Wanted:
    if mode == "tray":
        return Wanted(False, autostart)
    if mode == "scheduler":
        return Wanted(True, False)
    if mode == "manual":
        return Wanted(False, False)
    raise ValueError(f"unknown mode: {mode!r}")


def same_exe(a: str, b: str) -> bool:
    def norm(p: str) -> str:
        return os.path.normcase(os.path.normpath(p.replace("/", "\\").lower()))

    return norm(a) == norm(b)


def _task_ok(backend: Backend, exe: str) -> bool:
    cmd = backend.task_command()
    return cmd is not None and same_exe(cmd, exe)


def _run_ok(backend: Backend, exe: str) -> bool:
    return backend.run_value() == run_command(exe)


def _remove_unwanted(backend: Backend, want: Wanted, warnings: list[str]) -> None:
    if not want.task:
        try:
            if backend.task_command() is not None:
                backend.delete_task()
        except (RegistrationError, OSError) as e:
            warnings.append(MSG_CLEANUP_FAILED.format(e))
    if not want.run:
        try:
            if backend.run_value() is not None:
                backend.delete_run()
        except (RegistrationError, OSError) as e:
            warnings.append(MSG_CLEANUP_FAILED.format(e))


def reconcile(backend: Backend, mode: str, autostart: bool, exe: str) -> list[str]:
    want = wanted(mode, autostart)
    warnings: list[str] = []
    if want.task:
        try:
            if not _task_ok(backend, exe):
                backend.create_task(exe)
        except (RegistrationError, OSError) as e:
            warnings.append(MSG_FIX_FAILED.format(e))
    if want.run:
        try:
            if not _run_ok(backend, exe):
                backend.set_run(exe)
        except (RegistrationError, OSError) as e:
            warnings.append(MSG_FIX_FAILED.format(e))
    _remove_unwanted(backend, want, warnings)
    return warnings


@dataclass(frozen=True)
class SwitchResult:
    ok: bool
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


def switch(backend: Backend, store: SettingsStore, mode: str, autostart: bool, exe: str) -> SwitchResult:
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode!r}")
    want = wanted(mode, autostart)
    warnings: list[str] = []
    # What step (1) attempted and did not find in place; only those are undone.
    added_task = False
    added_run = False
    try:
        if want.task and not _task_ok(backend, exe):
            added_task = True
            backend.create_task(exe)
        if want.run and not _run_ok(backend, exe):
            added_run = True
            backend.set_run(exe)
        store.update(mode=mode, autostart=autostart)
    except (RegistrationError, OSError, ValueError) as e:
        if added_task:
            try:
                backend.delete_task()
            except RegistrationError as e2:
                warnings.append(MSG_CLEANUP_FAILED.format(e2))
        if added_run:
            try:
                backend.delete_run()
            except RegistrationError as e2:
                warnings.append(MSG_CLEANUP_FAILED.format(e2))
        return SwitchResult(False, MSG_SWITCH_FAILED.format(e), warnings)
    _remove_unwanted(backend, want, warnings)
    return SwitchResult(True, None, warnings)
