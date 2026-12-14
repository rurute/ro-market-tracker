"""Named mutexes shared by the app, the scheduled fetch and the installer."""
from __future__ import annotations

import os
from typing import Literal, Protocol

APP = "Local\\ROMarketTracker"
FETCH = "Local\\ROMarketTrackerFetch"
SETUP = "Local\\ROMarketTrackerSetup"

_SYNCHRONIZE = 0x00100000


class Mutexes(Protocol):
    def hold(self, name: str) -> object | None: ...
    def exists(self, name: str) -> bool: ...
    def release(self, handle: object | None) -> None: ...


class WinMutexes:
    """ctypes mutexes. Off Windows nothing is held and nothing exists."""

    def __init__(self) -> None:
        self._k32 = None
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
            k.CreateMutexW.restype = wintypes.HANDLE
            k.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
            k.OpenMutexW.restype = wintypes.HANDLE
            k.CloseHandle.argtypes = (wintypes.HANDLE,)
            k.CloseHandle.restype = wintypes.BOOL
            self._k32 = k

    def hold(self, name: str) -> object | None:
        if self._k32 is None:
            return None
        return self._k32.CreateMutexW(None, False, name) or None

    def exists(self, name: str) -> bool:
        if self._k32 is None:
            return False
        handle = self._k32.OpenMutexW(_SYNCHRONIZE, False, name)
        if not handle:
            return False
        self._k32.CloseHandle(handle)
        return True

    def release(self, handle: object | None) -> None:
        if handle is not None and self._k32 is not None:
            self._k32.CloseHandle(handle)


class FakeMutexes:
    """In-memory mutexes for tests; `calls` records the order."""

    def __init__(self, present: set[str] | None = None):
        self.present: set[str] = set(present) if present else set()
        self.held: list[str] = []
        self.released: list[str] = []
        self.calls: list[tuple[str, str]] = []

    def hold(self, name: str) -> object | None:
        self.calls.append(("hold", name))
        self.held.append(name)
        return name

    def exists(self, name: str) -> bool:
        self.calls.append(("exists", name))
        return name in self.present

    def release(self, handle: object | None) -> None:
        if handle is None:
            return
        self.calls.append(("release", str(handle)))
        self.released.append(str(handle))


def held_then_setup_absent(m: Mutexes, own: str) -> object | None | Literal[False]:
    """Hold `own` first, then check for setup, so setup cannot start between the two unseen."""
    handle = m.hold(own)
    if m.exists(SETUP):
        m.release(handle)
        return False
    return handle
