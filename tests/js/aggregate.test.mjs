import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const A = require("../../rotracker/report_assets/aggregate.js");
const { dailyStats, filterTrades, quantile, linePrice, rollingMedian, rollingBand, trendChange,
  bandPosition, axisRange, topCombos, summarize, dateRange } = A;

// trade = [log_date, unit_price, item_count, refining_level, has_card, has_enchant, grade_level,
//          adjusted_unit_price, card_status]
const t = (date, price, refine = 0, card = 0, grade = 0, enchant = 0, adjusted = null, status = card ? "pending" : "none") =>
  [date, price, 1, refine, card, enchant, grade, adjusted, status];
const NOW = "2026-12-13T12:00:00";
const near = (a, b) => Math.abs(a - b) < 1e-9;

test("dailyStats odd count", () => {
  const s = dailyStats([t("2026-12-01T01:00:00", 1), t("2026-12-01T02:00:00", 3), t("2026-12-01T03:00:00", 2)]);
  assert.deepEqual(s, [{ date: "2026-12-01", median: 2, min: 1, max: 3, count: 3 }]);
});

test("dailyStats days ascending", () => {
  const s = dailyStats([t("2026-12-02T00:00:00", 5), t("2026-12-01T00:00:00", 7)]);
  assert.deepEqual(s.map((d) => d.date), ["2026-12-01", "2026-12-02"]);
});

test("filterTrades by period", () => {
  const trades = [t("2026-11-28T23:00:00", 1), t("2026-11-30T00:00:00", 2), t("2026-12-13T10:00:00", 3)];
  const out = filterTrades(trades, { days: 14 }, NOW);
  assert.deepEqual(out.map((x) => x[1]), [2, 3]);
});

test("filterTrades by refine, card, enchant, grade", () => {
  const trades = [t("2026-12-01T00:00:00", 1, 7, 0, 0, 1), t("2026-12-01T00:00:00", 2, 0, 1, 0, 0), t("2026-12-01T00:00:00", 3, 7, 1, 2, 0)];
  const all = { days: null, refine: null, card: null, enchant: null, grade: null };
  assert.deepEqual(filterTrades(trades, { ...all, refine: new Set([7]) }, NOW).map((x) => x[1]), [1, 3]);
  assert.deepEqual(filterTrades(trades, { ...all, card: new Set([1]) }, NOW).map((x) => x[1]), [2, 3]);
  assert.deepEqual(filterTrades(trades, { ...all, enchant: new Set([1]) }, NOW).map((x) => x[1]), [1]);
  assert.deepEqual(filterTrades(trades, { ...all, grade: new Set([2]) }, NOW).map((x) => x[1]), [3]);
  assert.equal(filterTrades(trades, all, NOW).length, 3);
});

test("hoursSince and staleness", () => {
  const now = Date.parse("2026-12-13T20:00:00");
  assert.equal(A.hoursSince(now, "2026-12-13T12:00:00"), 8);
  assert.equal(A.hoursSince(now, null), Infinity);
  assert.equal(A.STALE_HOURS, 7);
});

test("quantile linear interpolation", () => {
  assert.equal(quantile([1, 2, 3, 4], 0.25), 1.75);
  assert.equal(quantile([1, 2, 3, 4], 0.5), 2.5);
  assert.equal(quantile([5], 0.25), 5);
  assert.equal(quantile([], 0.5), null);
});

test("linePrice picks unit, adjusted, or nothing", () => {
  assert.equal(linePrice(t("2026-12-01T00:00:00", 100)), 100);
  assert.equal(linePrice(t("2026-12-01T00:00:00", 100, 0, 1, 0, 0, 80, "ok")), 80);
  assert.equal(linePrice(t("2026-12-01T00:00:00", 100, 0, 1, 0, 0, null, "pending")), null);
  assert.equal(linePrice(t("2026-12-01T00:00:00", 100, 0, 1, 0, 0, null, "not_found")), null);
});

test("dateRange inclusive", () => {
  assert.deepEqual(dateRange("2026-11-30", "2026-12-02"), ["2026-11-30", "2026-12-01", "2026-12-02"]);
});

test("rollingMedian window, even count, history, faint", () => {
  const trades = [t("2026-12-01T01:00:00", 10), t("2026-12-02T01:00:00", 20), t("2026-12-02T02:00:00", 40),
    t("2026-12-03T01:00:00", 30)];
  const r = rollingMedian(trades, 3, ["2026-12-02", "2026-12-03"]);
  assert.equal(r[0].value, null);
  assert.equal(r[1].value, 25);
  assert.equal(r[1].n, 4);
  assert.equal(r[1].faint, true);
  const five = [...trades, t("2026-12-03T02:00:00", 50)];
  assert.equal(rollingMedian(five, 3, ["2026-12-03"])[0].faint, false);
  const pending = [...trades, t("2026-12-03T03:00:00", 999, 0, 1)];
  assert.equal(rollingMedian(pending, 3, ["2026-12-03"])[0].n, 4);
});

test("rollingBand gives 7-day quartiles", () => {
  const trades = [1, 2, 3, 4].map((p, i) => t(`2026-12-0${i + 1}T00:00:00`, p));
  const [b] = rollingBand(trades, 7, ["2026-12-04"]);
  assert.equal(b.q1, 1.75);
  assert.equal(b.q3, 3.25);
  assert.equal(rollingBand([], 7, ["2026-12-04"])[0].q1, null);
});

test("trendChange thresholds", () => {
  assert.equal(trendChange(102.1, 100).arrow, "↑");
  assert.equal(trendChange(102, 100).arrow, "→");
  assert.equal(trendChange(97.9, 100).arrow, "↓");
  assert.equal(trendChange(null, 100), null);
  assert.equal(trendChange(100, null), null);
});

test("bandPosition boundaries", () => {
  const p = [1, 2, 3, 4, 5];
  assert.equal(bandPosition(1.9, p), "below");
  assert.equal(bandPosition(2, p), "lower");
  assert.equal(bandPosition(3, p), "upper");
  assert.equal(bandPosition(4, p), "upper");
  assert.equal(bandPosition(4.1, p), "above");
  assert.equal(bandPosition(5, [5, 5, 5]), "upper");
  assert.equal(bandPosition(5, []), null);
  assert.equal(bandPosition(null, p), null);
});

test("axisRange margins and floor", () => {
  assert.deepEqual(axisRange([100]), { min: 90, max: 110 });
  assert.deepEqual(axisRange([0, 0]), { min: 0, max: 1 });
  const r = axisRange(Array.from({ length: 100 }, (_, i) => i + 1));
  assert.equal(r.min, 0);
  assert.ok(near(r.max, 107.524), r.max);
  const high = axisRange([1000, 1000, 1100]);
  assert.ok(high.min > 0);
  assert.equal(axisRange([]), null);
});

test("topCombos counts line-eligible trades only", () => {
  const d = "2026-12-01T00:00:00";
  const trades = [t(d, 1, 7), t(d, 2, 7), t(d, 3, 7), t(d, 4, 0), t(d, 5, 0),
    ...[1, 2, 3, 4, 5].map((p) => t(d, p, 9, 1))];
  const c = topCombos(trades);
  assert.equal(c.length, 2);
  assert.deepEqual(c[0], { refine: 7, enchant: 0, grade: 0, count: 3, median: 2 });
  assert.equal(c[1].refine, 0);
});

function daily(from, to, priceOf) {
  return dateRange(from, to).map((d) => t(`${d}T12:00:00`, priceOf(d)));
}

test("summarize trend up", () => {
  const trades = daily("2026-12-01", "2026-12-20", (d) => (d <= "2026-12-13" ? 100 : 110));
  const s = summarize(trades, "2026-12-20T12:00:00");
  assert.equal(s.line7.value, 110);
  assert.equal(s.line7.before, 100);
  assert.ok(near(s.line7.change.pct, 10));
  assert.equal(s.line7.change.arrow, "↑");
  assert.equal(s.line7.missing, null);
  assert.deepEqual(s.short, { pct: 0 });
  assert.deepEqual(s.band, { q1: 110, median: 110, q3: 110, position: "upper" });
  assert.equal(s.latest.price, 110);
  assert.equal(s.latest.adjusted, false);
  assert.equal(s.line28.value, null);
  assert.equal(s.line28.missing, "history");
  assert.equal(s.line28.historyDays, 20);
});

test("summarize with no recent trades", () => {
  const trades = daily("2026-11-01", "2026-11-30", () => 100);
  const s = summarize(trades, "2026-12-20T12:00:00");
  assert.equal(s.band, null);
  assert.equal(s.line7.value, null);
  assert.equal(s.line7.missing, "empty");
  assert.equal(s.line7.change, null);
  assert.equal(s.line28.value, 100);
  assert.equal(s.latest.price, 100);
  assert.equal(s.short, null);
  const later = summarize(trades, "2026-12-29T12:00:00");
  assert.equal(later.line28.value, null);
  assert.equal(later.line28.missing, "empty");
});

test("summarize with nothing at all", () => {
  const s = summarize([t("2026-12-01T00:00:00", 5, 0, 1)], NOW);
  assert.equal(s.latest, null);
  assert.equal(s.band, null);
  assert.equal(s.line7.missing, "history");
  assert.equal(s.line7.historyDays, 0);
});

test("summarize latest uses adjusted price", () => {
  const s = summarize([t("2026-12-13T00:00:00", 100, 0, 1, 0, 0, 70, "ok")], NOW);
  assert.deepEqual(s.latest, { log_date: "2026-12-13T00:00:00", price: 70, adjusted: true });
});

test("history counts from collection start, not the filtered selection", () => {
  const sel = daily("2026-12-10", "2026-12-13", () => 100);
  const s = summarize(sel, NOW, "2026-12-01");
  assert.equal(s.line7.value, 100);
  assert.equal(s.line7.missing, null);
  assert.equal(s.line28.missing, "history");
  assert.equal(s.line28.historyDays, 13);
  const r = rollingMedian(sel, 7, ["2026-12-12"], "2026-12-01");
  assert.equal(r[0].value, 100);
  const none = summarize([], NOW, "2026-12-01");
  assert.equal(none.line7.missing, "empty");
});
