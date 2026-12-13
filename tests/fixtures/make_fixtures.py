"""Write the trade-log test fixtures item_25865.json and item_470469.json.

All trade data in those two files is INVENTED by this script: the prices, dates,
worlds, maps, refine levels and slot contents are random draws from a seeded
generator, not records of real trades. Only the item names and IDs, the world
names, map names and card / enchant names (public game catalog data) are real,
and each row has the exact field names and value types the official trade-log
API returns.

The shapes the tests rely on:
- 1000 rows per item, newest first, the newest before 2026-12-13 12:00.
- 25865 (a stackable gem): many stack sizes, 15 days of history (older than
  the 14-day default view), price as int on Noatun and as str elsewhere.
- 470469 (equipment): refine levels 0 and 5-10, a few grade levels, enchants in
  card2-4, exactly two rows with a card in card1 (トリスカード, which the search
  fixture resolves, and [LoVA] 真化キマカード, which it does not), and groups of
  identical rows, which the API also returns.
- make_flag is always "0" (the URL asks for make_flag=0) and RandOption1-5 are
  always null, as in the API answers these fixtures were modelled on.

Run from anywhere: python3 tests/fixtures/make_fixtures.py
The output is deterministic; rerunning rewrites the same bytes.
"""
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
# Picked so that no log_date and no price value equals one in the real rows these files replaced.
SEED = 20262354

FIELDS = ["world_id", "item_name", "make_flag", "price", "item_count", "card_flag",
          "card1", "card2", "card3", "card4", "refining_level", "attribute_stone", "star_piece",
          "log_date", "mapname", "RandOption1", "RandOption2", "RandOption3", "RandOption4",
          "RandOption5", "GradeLevel", "world", "card_detail", "RandOption_detail"]

# (world_id, world, weight); the API sends price as int on Noatun and as str elsewhere.
WORLDS = [("15", "Noatun", 84), ("13", "Breidablik", 13), ("6", "Olrun", 3)]
MAPS = {
    "Noatun": [("プロンテラ市場", 90), ("魔法の都市ゲフェン", 7), ("港の都市アルベルタ", 3)],
    "Breidablik": [("ルーンミッドガッツ王国の首都プロンテラ", 80), ("プロンテラ市場", 15),
                   ("港の都市アルベルタ", 5)],
    "Olrun": [("港の都市アルベルタ", 60), ("魔法の都市ゲフェン", 40)],
}


def pick(rng, weighted):
    return rng.choices([w[:-1] if len(w) > 2 else w[0] for w in weighted],
                       weights=[w[-1] for w in weighted])[0]


def place(rng):
    world_id, world = pick(rng, WORLDS)
    return world_id, world, pick(rng, MAPS[world])


def fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S.000")


def timestamps(rng, n, start, end):
    """n distinct random times in [start, end), newest first."""
    span = int((end - start).total_seconds())
    secs = rng.sample(range(span), n)
    return [start + timedelta(seconds=s) for s in sorted(secs, reverse=True)]


def row(item_name, world_id, world, mapname, price, count, log_date, refine="0", grade="0",
        slots=(None, None, None, None)):
    filled = any(slots)
    values = {
        "world_id": world_id, "item_name": item_name, "make_flag": "0",
        "price": price if world == "Noatun" else str(price), "item_count": str(count),
        "card_flag": "1" if filled else "0",
        "card1": slots[0], "card2": slots[1], "card3": slots[2], "card4": slots[3],
        "refining_level": refine, "attribute_stone": False, "star_piece": False,
        "log_date": log_date, "mapname": mapname,
        "RandOption1": None, "RandOption2": None, "RandOption3": None, "RandOption4": None,
        "RandOption5": None, "GradeLevel": grade, "world": world, "card_detail": filled,
        "RandOption_detail": False,
    }
    return {k: values[k] for k in FIELDS}


GEM_COUNTS = [(1, 6), (5, 5), (10, 8), (20, 20), (30, 6), (40, 10), (50, 6), (100, 9),
              (150, 3), (200, 5), (300, 4), (500, 4), (1000, 2), (2500, 1), (4000, 1)]


def gem_rows(rng):
    """25865 時間の宝石: 1000 stack sales over 15 days, unit price drifting around 500k."""
    name = "時間の宝石"
    start, end = datetime(2026, 11, 28, 22, 0, 0), datetime(2026, 12, 13, 10, 40, 0)
    times = timestamps(rng, 999, start, end)
    rows = []
    for t in times:
        days = (t - start).total_seconds() / 86400
        unit = 470_000 + 4_500 * days + rng.gauss(0, 18_000)  # slow upward drift
        count = pick(rng, GEM_COUNTS) if rng.random() < 0.9 else rng.randint(2, 99)
        price = max(1_000, round(unit * count / 1_000) * 1_000)
        rows.append(row(name, *place(rng), price, count, fmt(t)))
    # Newest row: fixed values the tests assert (unit price 515,000 x 12).
    rows.insert(0, row(name, "15", "Noatun", "プロンテラ市場", 6_180_000, 12, "2026-12-13 10:48:17.000"))
    # Two different sales in the same second, as the API sometimes reports.
    i = 400
    price = int(rows[i]["price"]) + 2_000
    rows.insert(i + 1, dict(rows[i], price=price if rows[i]["world"] == "Noatun" else str(price)))
    rows.pop()  # keep 1000 rows; the oldest is now the second-oldest draw
    return rows


# Equipment refine levels: (refine, weight, base price in zeny).
REFINES = [("0", 330, 105_000_000), ("4", 1, 118_000_000), ("5", 1, 140_000_000),
           ("6", 14, 260_000_000), ("7", 510, 470_000_000), ("8", 78, 1_600_000_000),
           ("9", 56, 5_200_000_000), ("10", 8, 21_000_000_000)]
# (card3, card4) enchant pairs, with weights. These pairings are invented: none of
# them occurs in the real rows these fixtures replaced, so no slot combination is real.
ENCHANT_PAIRS = [(("豪傑", "Def100%無視"), 6), (("極限の魔力", "アナザーアルカナ"), 6),
                 (("極限の魔力", "Def100%無視"), 2), (("シンソウの王", "Def100%無視"), 2),
                 (("真理の解放", "極限の魔力"), 3), (("真理の解放", "Def100%無視"), 1)]


def slots_for(rng):
    """Enchants only (no card): card3 and card4 both filled, rarely card2 too."""
    c2 = "悠遠なる天上の都" if rng.random() < 0.06 else None
    return (None, c2, *pick(rng, ENCHANT_PAIRS))


def round_price(p):
    """Round to a half step (x.5M below 1G, x5M above): asks are round, but not too round."""
    step = 10_000_000 if p >= 1_000_000_000 else 1_000_000
    return max(1, round(p / step)) * step + step // 2


def equip_rows(rng):
    """470469 レイディアントアビスグリーブ[1]: 1000 single sales over 11 days."""
    name = "レイディアントアビスグリーブ[1]"
    start, end = datetime(2026, 12, 2, 21, 0, 0), datetime(2026, 12, 13, 8, 10, 0)
    sales = []  # (row, copies)
    total = 0
    while total < 1000 - 2:
        refine, base = pick(rng, [((r, b), w) for r, w, b in REFINES])
        grade = pick(rng, [("0", 95), ("1", 3), ("2", 2)]) if refine in ("7", "8", "9") else "0"
        slots = slots_for(rng) if refine != "0" and rng.random() < 0.09 else (None,) * 4
        price = base * rng.uniform(0.85, 1.2) * (1.08 if any(slots) else 1) * (1 + 0.4 * int(grade))
        copies = 1 if any(slots) else pick(rng, [(1, 80), (2, 9), (3, 5), (4, 2), (5, 2), (8, 1), (11, 1)])
        copies = min(copies, 1000 - 2 - total)
        sales.append(((refine, grade, slots, round_price(price)), copies))
        total += copies
    # The only two rows with a card: one resolvable, one not.
    sales.insert(37, (("8", "0", ("トリスカード", None, "豪傑", None), 1_755_000_000), 1))
    sales.insert(512, (("7", "0", ("[LoVA] 真化キマカード", None, None, "極限の魔力"), 520_500_000), 1))
    # A refine +7 row with 極限の魔力 in card3 (asserted by test_db and test_normalize).
    if not any(s[0][0] == "7" and s[0][2][2] == "極限の魔力" for s in sales):
        raise SystemExit("seed gives no +7 row with 極限の魔力 in card3; pick another SEED")
    times = timestamps(rng, len(sales), start, end)
    rows = []
    for ((refine, grade, slots, price), copies), t in zip(sales, times):
        world_id, world, mapname = place(rng)
        rows += [row(name, world_id, world, mapname, price, 1, fmt(t), refine, grade, slots)] * copies
    return rows


def dump(rows, path):
    assert len(rows) == 1000
    dates = [r["log_date"] for r in rows]
    assert dates == sorted(dates, reverse=True)
    path.write_bytes(json.dumps(rows, separators=(",", ":")).encode("ascii"))


def main():
    rng = random.Random(SEED)
    dump(gem_rows(rng), HERE / "item_25865.json")
    dump(equip_rows(rng), HERE / "item_470469.json")


if __name__ == "__main__":
    main()
