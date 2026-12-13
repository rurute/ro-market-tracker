from __future__ import annotations

import logging
import sys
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


def setup_logging(log_dir: Path, today: Callable[[], str]) -> None:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("rotracker")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    root.setLevel(logging.INFO)
    root.propagate = False
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = DailyFileHandler(log_dir, today)
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        root.addHandler(sh)
