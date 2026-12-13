from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ItemConfig:
    id: int
    memo: str | None = None


class ConfigError(Exception):
    pass


def load_config(path: Path) -> list[ItemConfig]:
    import yaml  # lazy: the frozen app does not bundle PyYAML

    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"{path}: file not found") from None
    except OSError as e:
        raise ConfigError(f"{path}: cannot read ({e})") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(e, "problem", None) or "syntax error"
        raise ConfigError(f"{path}: invalid YAML{where}: {problem}") from None

    if not isinstance(data, dict) or not isinstance(data.get("items"), list) or not data["items"]:
        raise ConfigError(f"{path}: 'items' must be a non-empty list")

    items: list[ItemConfig] = []
    seen: set[int] = set()
    for i, entry in enumerate(data["items"], start=1):
        if not isinstance(entry, dict):
            raise ConfigError(f"{path}: items[{i}] must be a mapping with 'id'")
        item_id = entry.get("id")
        # bool is a subclass of int; reject it explicitly.
        if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0:
            raise ConfigError(f"{path}: items[{i}].id must be a positive integer, got {item_id!r}")
        memo = entry.get("memo")
        if memo is not None and not isinstance(memo, str):
            memo = str(memo)
        if item_id in seen:
            raise ConfigError(f"{path}: duplicate item id {item_id}")
        seen.add(item_id)
        items.append(ItemConfig(item_id, memo))
    return items
