// Daily aggregation and filtering for the report. Works in the browser (window.ROAgg)
// and in Node (module.exports) for tests.
// trade = [log_date, unit_price, item_count, refining_level, card_flag, grade_level]
(function (root) {
  "use strict";

  function addDays(dateStr, delta) {
    const d = new Date(dateStr + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() + delta);
    return d.toISOString().slice(0, 10);
  }

  function filterTrades(trades, opts, nowIso) {
    const cutoff = opts.days == null ? null : addDays(nowIso.slice(0, 10), -(opts.days - 1));
    return trades.filter(
      (t) =>
        (cutoff == null || t[0].slice(0, 10) >= cutoff) &&
        (opts.refine == null || opts.refine.has(t[3])) &&
        (opts.card == null || opts.card.has(t[4])) &&
        (opts.grade == null || opts.grade.has(t[5]))
    );
  }

  function median(sorted) {
    const n = sorted.length;
    const m = Math.floor(n / 2);
    return n % 2 ? sorted[m] : (sorted[m - 1] + sorted[m]) / 2;
  }

  function dailyStats(trades) {
    const byDay = new Map();
    for (const t of trades) {
      const day = t[0].slice(0, 10);
      if (!byDay.has(day)) byDay.set(day, []);
      byDay.get(day).push(t[1]);
    }
    return [...byDay.keys()].sort().map((date) => {
      const prices = byDay.get(date).slice().sort((a, b) => a - b);
      return { date, median: median(prices), min: prices[0], max: prices[prices.length - 1], count: prices.length };
    });
  }

  // A run is every 3 hours; more than about two missed runs means collection has stopped.
  const STALE_HOURS = 7;

  function hoursSince(nowMs, iso) {
    if (!iso) return Infinity;
    return (nowMs - Date.parse(iso)) / 3600000;
  }

  const api = { filterTrades, dailyStats, hoursSince, STALE_HOURS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof window !== "undefined") window.ROAgg = api;
})(this);
