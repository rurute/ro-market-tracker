"""settings.json store: mode / autostart / window size."""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

MODES = ("tray", "scheduler", "manual")


@dataclass(frozen=True)
class Settings:
    mode: str = "tray"
    autostart: bool = False
    window_size: tuple[int, int] = (1280, 860)


def _parse(raw: object) -> Settings:
    """Raise ValueError when the content is not valid."""
    if not isinstance(raw, dict):
        raise ValueError("top level is not an object")
    d = Settings()
    mode = raw.get("mode", d.mode)
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError(f"unknown mode: {mode!r}")
    autostart = raw.get("autostart", d.autostart)
    if not isinstance(autostart, bool):
        raise ValueError("autostart is not a bool")
    size = raw.get("window_size", list(d.window_size))
    if (
        not isinstance(size, (list, tuple))
        or len(size) != 2
        or not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in size)
    ):
        raise ValueError("window_size is not [w, h]")
    return Settings(mode=mode, autostart=autostart, window_size=(size[0], size[1]))


class SettingsStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()

    def load(self) -> Settings:
        with self._lock:
            try:
                text = self.path.read_text(encoding="utf-8-sig")
                return _parse(json.loads(text))
            except FileNotFoundError:
                return Settings()
            except OSError as e:
                log.warning("cannot read %s: %s", self.path, e)
                return Settings()
            except ValueError as e:  # includes JSONDecodeError, UnicodeDecodeError
                bad = self.path.with_name(self.path.name + ".bad")
                log.warning("invalid %s (%s); moving to %s", self.path, e, bad)
                try:
                    os.replace(self.path, bad)
                except OSError as e2:
                    log.warning("cannot move %s: %s", self.path, e2)
                return Settings()

    def save(self, s: Settings) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            data = {
                "mode": s.mode,
                "autostart": s.autostart,
                "window_size": list(s.window_size),
            }
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def update(self, **changes) -> Settings:
        with self._lock:
            new = dataclasses.replace(self.load(), **changes)
            self.save(new)
            return new
