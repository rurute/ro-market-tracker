"""Cross-process request slot: one outgoing request at a time, kept in a SQLite row."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar
from uuid import uuid4

from rotracker.api import FetchError

T = TypeVar("T")


class SlotBusy(FetchError):
    """The request slot could not be acquired within the wait limit."""


def new_holder() -> str:
    return f"{os.getpid()}-{threading.get_ident()}-{uuid4().hex[:6]}"


class RequestSlot:
    def __init__(self, db_path: Path, holder: str, *, clock=time.time, sleep=time.sleep,
                 lease: float = 90.0, renew_every: float = 30.0, gap: float = 2.0,
                 poll: float = 0.2):
        self.db_path = Path(db_path)
        self.holder = holder
        self.clock = clock
        self.sleep = sleep
        self.lease = lease
        self.renew_every = renew_every
        self.gap = gap
        self.poll = poll
        self._expires = 0.0
        self._stop: threading.Event | None = None
        self._thread: threading.Thread | None = None

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=30, isolation_level=None)

    def acquire(self, wait_max: float) -> bool:
        deadline = self.clock() + wait_max
        conn = self._connect()
        try:
            while True:
                if self._try_take(conn):
                    self._start_renewal()
                    return True
                if self.clock() >= deadline:
                    return False
                self.sleep(self.poll)  # no transaction is open here
        finally:
            conn.close()

    def _try_take(self, conn: sqlite3.Connection) -> bool:
        conn.execute("BEGIN IMMEDIATE")
        try:
            holder, expires, next_allowed = conn.execute(
                "SELECT holder, expires_at, next_allowed_at FROM request_slot WHERE id = 1").fetchone()
            now = self.clock()
            free = holder is None or (expires is not None and expires < now)
            if not (free and (next_allowed or 0) <= now):
                conn.execute("COMMIT")
                return False
            self._expires = now + self.lease
            conn.execute("UPDATE request_slot SET holder = ?, expires_at = ? WHERE id = 1",
                         (self.holder, self._expires))
            conn.execute("COMMIT")
            return True
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    def release(self, sent: bool) -> None:
        self._stop_renewal()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                (holder,) = conn.execute("SELECT holder FROM request_slot WHERE id = 1").fetchone()
                if holder == self.holder:
                    if sent:
                        conn.execute(
                            "UPDATE request_slot SET holder = NULL, expires_at = NULL, "
                            "next_allowed_at = ? WHERE id = 1", (self.clock() + self.gap,))
                    else:
                        conn.execute(
                            "UPDATE request_slot SET holder = NULL, expires_at = NULL WHERE id = 1")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()

    def expires_at(self) -> float:
        return self._expires

    def _start_renewal(self) -> None:
        self._stop_renewal()
        stop = threading.Event()
        self._stop = stop
        self._thread = threading.Thread(target=self._renew_loop, args=(stop,), daemon=True)
        self._thread.start()

    def _stop_renewal(self) -> None:
        if self._stop is not None:
            self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join()
        self._stop = None
        self._thread = None

    _stop_renewal_for_test = _stop_renewal

    def _renew_loop(self, stop: threading.Event) -> None:
        conn = self._connect()
        try:
            while not stop.wait(self.renew_every):
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    new = self.clock() + self.lease
                    held = conn.execute(
                        "UPDATE request_slot SET expires_at = ? WHERE id = 1 AND holder = ?",
                        (new, self.holder)).rowcount
                    if held:
                        conn.execute(
                            "UPDATE items SET fetching_until = ? WHERE fetching_holder = ?",
                            (new, self.holder))
                    conn.execute("COMMIT")
                except sqlite3.Error:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    continue
                if not held:
                    return  # the slot is no longer ours
                self._expires = new
        finally:
            conn.close()


def run_with_slot(slot: RequestSlot, wait_max: float, fn: Callable[..., T], *args) -> T:
    if not slot.acquire(wait_max):
        raise SlotBusy(f"request slot busy for {wait_max}s")
    try:
        return fn(*args)
    finally:
        slot.release(sent=True)
