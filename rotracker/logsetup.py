from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from typing import Callable


class DailyFileHandler(logging.Handler):
    """Writes to log_dir/<today>.log, reopening when today() changes."""

    def __init__(self, log_dir: Path, today: Callable[[], str]) -> None:
        super().__init__()
        self.log_dir = Path(log_dir)
        self._today = today
        self._day: str | None = None
        self._fh: logging.FileHandler | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            day = self._today()
            if self._fh is None or day != self._day:
                if self._fh is not None:
                    self._fh.close()
                self.log_dir.mkdir(parents=True, exist_ok=True)
                self._fh = logging.FileHandler(self.log_dir / f"{day}.log", encoding="utf-8")
                self._fh.setFormatter(self.formatter)
                self._day = day
            self._fh.emit(record)
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None
        super().close()


class _Formatter(logging.Formatter):
    """Lines from other libraries' loggers (pywebview, pystray) carry their logger name."""

    def formatMessage(self, record: logging.LogRecord) -> str:
        line = super().formatMessage(record)
        if record.name == "rotracker" or record.name.startswith("rotracker."):
            return line
        head = f"{record.levelname} "
        return line.replace(head, f"{head}[{record.name}] ", 1)


def setup_logging(log_dir: Path, today: Callable[[], str]) -> None:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("rotracker")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    root.setLevel(logging.INFO)
    root.propagate = False
    fmt = _Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = DailyFileHandler(log_dir, today)
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        root.addHandler(sh)


LIBRARY_LOGGERS = ("pywebview", "pystray")


def capture_app_logs(names: tuple[str, ...] = LIBRARY_LOGGERS) -> None:
    """App only: send library loggers and uncaught exceptions to the rotracker log.

    Call after setup_logging and before importing pywebview: pywebview adds its own stderr handler
    only when its logger has none yet (webview/__init__.py _setup_logger).
    """
    log = logging.getLogger("rotracker")
    for name in names:
        lg = logging.getLogger(name)
        for h in list(lg.handlers):
            lg.removeHandler(h)
        for h in log.handlers:
            lg.addHandler(h)
        lg.setLevel(logging.INFO)
        lg.propagate = False

    def sys_hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        log.error("uncaught exception", exc_info=(exc_type, exc, tb))

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread is not None else "?"
        log.error("uncaught exception in thread %s", name,
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook
