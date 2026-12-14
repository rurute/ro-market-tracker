from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class AppPaths:
    data_dir: Path
    db: Path
    log_dir: Path
    settings: Path
    app_json: Path

    @property
    def updates_dir(self) -> Path:
        return self.data_dir / "updates"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_paths(frozen: bool | None = None, env: Mapping[str, str] = os.environ) -> AppPaths:
    """Where data lives. Does not create directories."""
    if frozen is None:
        frozen = is_frozen()
    if frozen:
        data_dir = Path(env["LOCALAPPDATA"]) / "ROMarketTracker"
        log_dir = data_dir / "logs"
    else:
        data_dir = Path("data")
        log_dir = Path("logs")
    return AppPaths(
        data_dir=data_dir,
        db=data_dir / "market.db",
        log_dir=log_dir,
        settings=data_dir / "settings.json",
        app_json=data_dir / "app.json",
    )
