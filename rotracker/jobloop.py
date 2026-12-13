from __future__ import annotations

import logging
import threading
import time
from typing import Callable

log = logging.getLogger("rotracker")


class JobLoop:
    """Runs `run_once` after `first_delay`, then every `interval` seconds from the previous start.

    All runs (any loop thread, or run_now) share one lock taken non-blocking, so runs never overlap;
    a run that cannot take the lock is skipped. stop() never waits for a run in flight.
    """

    def __init__(self, run_once: Callable[[], object], *, first_delay: float = 60.0, interval: float = 3600.0):
        self._run_once = run_once
        self._first_delay = first_delay
        self._interval = interval
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._stop: threading.Event | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        with self._state_lock:
            return self._thread is not None and self._stop is not None and not self._stop.is_set()

    def start(self) -> None:
        with self._state_lock:
            if self._thread is not None and self._stop is not None and not self._stop.is_set():
                return
            stop = threading.Event()
            thread = threading.Thread(target=self._loop, args=(stop,), name="jobloop", daemon=True)
            self._stop, self._thread = stop, thread
            thread.start()

    def stop(self) -> None:
        with self._state_lock:
            if self._stop is not None:
                self._stop.set()

    def run_now(self) -> bool:
        if self._run_lock.locked():
            return False
        threading.Thread(target=self._run_guarded, name="jobloop-now", daemon=True).start()
        return True

    def _run_guarded(self) -> None:
        if not self._run_lock.acquire(blocking=False):
            log.info("job run skipped: previous run still in progress")
            return
        try:
            self._run_once()
        except Exception:
            log.exception("job run failed")
        finally:
            self._run_lock.release()

    def _loop(self, stop: threading.Event) -> None:
        if stop.wait(self._first_delay):
            return
        while not stop.is_set():
            started = time.monotonic()
            self._run_guarded()
            target = started + self._interval
            now = time.monotonic()
            while target <= now:  # a long run swallows the ticks it covered
                target += self._interval
            if stop.wait(target - now):
                return
