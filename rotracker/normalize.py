"""Normalize raw API rows into Trade records and assign dedup keys."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass

_LOG_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})(\.\d+)?$")


@dataclass(frozen=True)
class Trade:
    item_id: int
    item_name: str | None
    world_id: int
    world: str | None
    log_date: str
    price_total: int
    item_count: int
    unit_price: float
    refining_level: int
    grade_level: int
    card_flag: int
    card1: str | None
    card2: str | None
    card3: str | None
    card4: str | None
    rand_option1: str | None
    rand_option2: str | None
    rand_option3: str | None
    rand_option4: str | None
    rand_option5: str | None
    attribute_stone: str | None
    star_piece: str | None
    mapname: str | None
    make_flag: int
    has_card: int = 0
    has_enchant: int = 0


class BadTradeRow(ValueError):
    pass


def is_card_name(name: str | None) -> bool:
    return bool(name) and name.endswith("カード")


def slot_flags(slots: list[str | None]) -> tuple[int, int]:
    filled = [s for s in slots if s]
    has_card = int(any(is_card_name(s) for s in filled))
    has_enchant = int(any(not is_card_name(s) for s in filled))
    return has_card, has_enchant


def parse_log_date(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    m = _LOG_DATE.match(value.strip())
    if not m:
        return None
    return f"{m.group(1)}T{m.group(2)}"


def _to_int(value: object, field: str) -> int:
    if isinstance(value, bool):
        raise BadTradeRow(f"{field}: not an integer: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            pass
    raise BadTradeRow(f"{field}: not an integer: {value!r}")


def _opt_int(raw: dict, field: str) -> int:
    value = raw.get(field)
    if value is None or value == "":
        return 0
    return _to_int(value, field)


def _opt_text(value: object) -> str | None:
    if value is None or value is False or value == "":
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _name(value: object) -> str | None:
    return None if value is None else str(value)


def normalize_trade(raw: dict, item_id: int) -> Trade:
    if not isinstance(raw, dict):
        raise BadTradeRow(f"row is not an object: {raw!r}")
    log_date = parse_log_date(raw.get("log_date"))
    if log_date is None:
        raise BadTradeRow(f"log_date: invalid: {raw.get('log_date')!r}")
    if raw.get("price") is None:
        raise BadTradeRow("price: missing")
    if raw.get("item_count") is None:
        raise BadTradeRow("item_count: missing")
    price = _to_int(raw["price"], "price")
    count = _to_int(raw["item_count"], "item_count")
    if count <= 0:
        raise BadTradeRow(f"item_count: must be positive: {count}")
    if price < 0:
        raise BadTradeRow(f"price: must not be negative: {price}")
    slots = [_opt_text(raw.get(f"card{i}")) for i in range(1, 5)]
    has_card, has_enchant = slot_flags(slots)
    return Trade(
        item_id=item_id,
        item_name=_name(raw.get("item_name")),
        world_id=_opt_int(raw, "world_id"),
        world=_name(raw.get("world")),
        log_date=log_date,
        price_total=price,
        item_count=count,
        unit_price=price / count,
        refining_level=_opt_int(raw, "refining_level"),
        grade_level=_opt_int(raw, "GradeLevel"),
        card_flag=_opt_int(raw, "card_flag"),
        card1=slots[0],
        card2=slots[1],
        card3=slots[2],
        card4=slots[3],
        rand_option1=_opt_text(raw.get("RandOption1")),
        rand_option2=_opt_text(raw.get("RandOption2")),
        rand_option3=_opt_text(raw.get("RandOption3")),
        rand_option4=_opt_text(raw.get("RandOption4")),
        rand_option5=_opt_text(raw.get("RandOption5")),
        attribute_stone=_opt_text(raw.get("attribute_stone")),
        star_piece=_opt_text(raw.get("star_piece")),
        mapname=_name(raw.get("mapname")),
        make_flag=_opt_int(raw, "make_flag"),
        has_card=has_card,
        has_enchant=has_enchant,
    )


def _key_hash(t: Trade) -> str:
    fields = [
        t.item_id, t.world_id, t.log_date, t.price_total, t.item_count,
        t.refining_level, t.grade_level, t.card_flag,
        t.card1, t.card2, t.card3, t.card4,
        t.rand_option1, t.rand_option2, t.rand_option3, t.rand_option4, t.rand_option5,
        t.attribute_stone, t.star_piece, t.make_flag,
    ]
    canonical = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def assign_trade_keys(trades: list[Trade]) -> list[tuple[str, Trade]]:
    seen: Counter[str] = Counter()
    keyed: list[tuple[str, Trade]] = []
    for t in trades:
        h = _key_hash(t)
        keyed.append((f"{h}:{seen[h]}", t))
        seen[h] += 1
    return keyed
