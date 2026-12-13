import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { dailyStats, filterTrades } = require("../../rotracker/report_assets/aggregate.js");

// trade = [log_date, unit_price, item_count, refining_level, card_flag, grade_level]
const t = (date, price, refine = 0, card = 0, grade = 0) => [date, price, 1, refine, card, grade];
const NOW = "2026-12-13T12:00:00";

test("dailyStats odd count", () => {
  const s = dailyStats([t("2026-12-01T01:00:00", 1), t("2026-12-01T02:00:00", 3), t("2026-12-01T03:00:00", 2)]);
  assert.deepEqual(s, [{ date: "2026-12-01", median: 2, min: 1, max: 3, count: 3 }]);
});

test("dailyStats even count averages middle two", () => {
  const s = dailyStats([1, 2, 3, 4].map((p, i) => t(`2026-12-01T0${i}:00:00`, p)));
  assert.equal(s[0].median, 2.5);
});

test("dailyStats days ascending", () => {
  const s = dailyStats([t("2026-12-02T00:00:00", 5), t("2026-12-01T00:00:00", 7)]);
  assert.deepEqual(s.map((d) => d.date), ["2026-12-01", "2026-12-02"]);
});

test("filterTrades by period", () => {
  const trades = [t("2026-11-28T23:00:00", 1), t("2026-11-30T00:00:00", 2), t("2026-12-13T10:00:00", 3)];
  const out = filterTrades(trades, { days: 14, refine: null, card: null, grade: null }, NOW);
  assert.deepEqual(out.map((x) => x[1]), [2, 3]);
});

test("filterTrades by refine, card, grade", () => {
  const trades = [t("2026-12-01T00:00:00", 1, 7, 0, 0), t("2026-12-01T00:00:00", 2, 0, 1, 0), t("2026-12-01T00:00:00", 3, 7, 1, 2)];
  const all = { days: null, refine: null, card: null, grade: null };
  assert.deepEqual(filterTrades(trades, { ...all, refine: new Set([7]) }, NOW).map((x) => x[1]), [1, 3]);
  assert.deepEqual(filterTrades(trades, { ...all, card: new Set([1]) }, NOW).map((x) => x[1]), [2, 3]);
  assert.deepEqual(filterTrades(trades, { ...all, grade: new Set([2]) }, NOW).map((x) => x[1]), [3]);
  assert.equal(filterTrades(trades, all, NOW).length, 3);
});

test("hoursSince and staleness", () => {
  const { hoursSince, STALE_HOURS } = require("../../rotracker/report_assets/aggregate.js");
  const now = Date.parse("2026-12-13T20:00:00");
  assert.equal(hoursSince(now, "2026-12-13T12:00:00"), 8);
  assert.equal(hoursSince(now, null), Infinity);
  assert.equal(STALE_HOURS, 7);
  assert.ok(hoursSince(now, "2026-12-13T12:00:00") > STALE_HOURS);
  assert.ok(!(hoursSince(now, "2026-12-13T15:00:00") > STALE_HOURS));
});
