// Calculations for the report. Works in the browser (window.ROAgg) and in Node
// (module.exports) for tests. All functions are pure.
// trade = [log_date, unit_price, item_count, refining_level, has_card, has_enchant,
//          grade_level, adjusted_unit_price, card_status]
(function (root) {
  "use strict";

  const I = { date: 0, unit: 1, count: 2, refine: 3, card: 4, enchant: 5, grade: 6, adjusted: 7, status: 8 };
  const FAINT_BELOW = 5; // fewer trades than this in a window → faint line point
  const ARROW_PCT = 2; // beyond ±2% → ↑ / ↓
  const BAND_DAYS = 7;

  function addDays(dateStr, delta) {
    const d = new Date(dateStr + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() + delta);
    return d.toISOString().slice(0, 10);
  }

  function daysBetween(a, b) {
    return Math.round((Date.parse(b + "T00:00:00Z") - Date.parse(a + "T00:00:00Z")) / 86400000);
  }

  function dateRange(from, to) {
    const out = [];
    for (let d = from; d <= to; d = addDays(d, 1)) out.push(d);
    return out;
  }

  // Price used for lines, summary, band and combos; null = shown only as a point.
  function linePrice(t) {
    if (!t[I.card]) return t[I.unit];
    return t[I.status] === "ok" ? t[I.adjusted] : null;
  }

  // PERCENTILE.INC: linear interpolation at (n - 1) * p over sorted values.
  function quantile(sorted, p) {
    const n = sorted.length;
    if (!n) return null;
    const pos = (n - 1) * p;
    const lo = Math.floor(pos);
    const hi = Math.ceil(pos);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
  }

  const sortNum = (xs) => xs.slice().sort((a, b) => a - b);
  const median = (sorted) => quantile(sorted, 0.5);

  function filterTrades(trades, opts, nowIso) {
    const cutoff = opts.days == null ? null : addDays(nowIso.slice(0, 10), -(opts.days - 1));
    const ok = (set, v) => set == null || set.has(v);
    return trades.filter(
      (t) =>
        (cutoff == null || t[I.date].slice(0, 10) >= cutoff) &&
        ok(opts.refine, t[I.refine]) &&
        ok(opts.card, t[I.card]) &&
        ok(opts.enchant, t[I.enchant]) &&
        ok(opts.grade, t[I.grade])
    );
  }

  function dailyStats(trades) {
    const byDay = new Map();
    for (const t of trades) {
      const day = t[I.date].slice(0, 10);
      if (!byDay.has(day)) byDay.set(day, []);
      byDay.get(day).push(t[I.unit]);
    }
    return [...byDay.keys()].sort().map((date) => {
      const prices = sortNum(byDay.get(date));
      return { date, median: median(prices), min: prices[0], max: prices[prices.length - 1], count: prices.length };
    });
  }

  // Line-eligible prices grouped by day, plus the first day with any of them.
  // historyStart: first day of collection for the item (all trades, unfiltered). When given,
  // "not enough history" is measured from it rather than from the filtered selection.
  function eligibleByDay(trades, historyStart) {
    const byDay = new Map();
    let first = null;
    for (const t of trades) {
      const p = linePrice(t);
      if (p == null) continue;
      const day = t[I.date].slice(0, 10);
      if (!byDay.has(day)) byDay.set(day, []);
      byDay.get(day).push(p);
      if (first == null || day < first) first = day;
    }
    return { byDay, first: historyStart || first };
  }

  function windowPrices(byDay, date, windowDays) {
    const out = [];
    for (let i = 0; i < windowDays; i++) {
      const xs = byDay.get(addDays(date, -i));
      if (xs) out.push(...xs);
    }
    return sortNum(out);
  }

  // Value at one date: {value, n, missing}. missing = "history" | "empty" | null.
  function windowMedian(index, windowDays, date) {
    if (index.first == null || date < addDays(index.first, windowDays - 1)) {
      return { value: null, n: 0, missing: "history" };
    }
    const prices = windowPrices(index.byDay, date, windowDays);
    if (!prices.length) return { value: null, n: 0, missing: "empty" };
    return { value: median(prices), n: prices.length, missing: null };
  }

  function rollingMedian(trades, windowDays, dates, historyStart) {
    const index = eligibleByDay(trades, historyStart);
    return dates.map((date) => {
      const w = windowMedian(index, windowDays, date);
      return { date, value: w.value, n: w.n, faint: w.n < FAINT_BELOW };
    });
  }

  function rollingBand(trades, windowDays, dates) {
    const { byDay } = eligibleByDay(trades);
    return dates.map((date) => {
      const prices = windowPrices(byDay, date, windowDays);
      return { date, q1: quantile(prices, 0.25), q3: quantile(prices, 0.75), n: prices.length };
    });
  }

  function trendChange(now, before) {
    if (now == null || before == null || before === 0) return null;
    const pct = ((now - before) / before) * 100;
    return { pct, arrow: pct > ARROW_PCT ? "↑" : pct < -ARROW_PCT ? "↓" : "→" };
  }

  function bandPosition(x, prices) {
    if (x == null || !prices.length) return null;
    const s = sortNum(prices);
    const q1 = quantile(s, 0.25);
    const med = quantile(s, 0.5);
    const q3 = quantile(s, 0.75);
    if (x < q1) return "below";
    if (x < med) return "lower";
    if (x <= q3) return "upper";
    return "above";
  }

  function axisRange(prices) {
    if (!prices.length) return null;
    const s = sortNum(prices);
    const lo = quantile(s, 0.02);
    const hi = quantile(s, 0.98);
    const margin = hi === lo ? Math.max(hi * 0.1, 1) : (hi - lo) * 0.1;
    return { min: Math.max(0, lo - margin), max: hi + margin };
  }

  function topCombos(trades, limit = 8) {
    const groups = new Map();
    for (const t of trades) {
      const p = linePrice(t);
      if (p == null) continue;
      const key = `${t[I.refine]}|${t[I.enchant]}|${t[I.grade]}`;
      if (!groups.has(key)) groups.set(key, { refine: t[I.refine], enchant: t[I.enchant], grade: t[I.grade], prices: [] });
      groups.get(key).prices.push(p);
    }
    return [...groups.values()]
      .map((g) => ({ refine: g.refine, enchant: g.enchant, grade: g.grade, count: g.prices.length, median: median(sortNum(g.prices)) }))
      .sort((a, b) => b.count - a.count || a.refine - b.refine || a.enchant - b.enchant || a.grade - b.grade)
      .slice(0, limit);
  }

  function summarize(trades, generatedIso, historyStart) {
    const base = generatedIso.slice(0, 10);
    const index = eligibleByDay(trades, historyStart);
    const historyDays = index.first == null ? 0 : daysBetween(index.first, base) + 1;

    let latest = null;
    for (const t of trades) {
      const p = linePrice(t);
      if (p == null) continue;
      if (latest == null || t[I.date] > latest.log_date) latest = { log_date: t[I.date], price: p, adjusted: !!t[I.card] };
    }

    const line = (n) => {
      const now = windowMedian(index, n, base);
      const before = windowMedian(index, n, addDays(base, -7));
      return { value: now.value, before: before.value, change: trendChange(now.value, before.value), missing: now.missing, historyDays };
    };
    const line3 = windowMedian(index, 3, base).value;
    const line7 = line(7);
    const short = line3 != null && line7.value ? { pct: ((line3 - line7.value) / line7.value) * 100 } : null;

    const recent = windowPrices(index.byDay, base, BAND_DAYS);
    const band = recent.length
      ? {
          q1: quantile(recent, 0.25),
          median: quantile(recent, 0.5),
          q3: quantile(recent, 0.75),
          position: bandPosition(latest && latest.price, recent),
        }
      : null;

    return { latest, line7, line28: line(28), short, band };
  }

  // K / M / G with 3 significant digits, no trailing zeros, no "z" (spec §5).
  const UNITS = [[1e9, "G"], [1e6, "M"], [1e3, "K"]];

  function trimZeros(str) {
    return str.includes(".") ? str.replace(/0+$/, "").replace(/\.$/, "") : str;
  }

  function compactNumber(v) {
    if (v === 0) return "0";
    const scales = [[1, ""], [1e3, "K"], [1e6, "M"], [1e9, "G"]];
    let k = scales.length - 1;
    while (k > 0 && Math.abs(v) < scales[k][0]) k--;
    let r = Number((v / scales[k][0]).toPrecision(3));
    if (Math.abs(r) >= 1000 && k < scales.length - 1) {
      k++;
      r = Number((v / scales[k][0]).toPrecision(3));
    }
    return trimZeros(r.toString()) + scales[k][1];
  }

  // Fewest decimals that write x exactly (x already rounded).
  function decimalsOf(x) {
    for (let d = 0; d <= 20; d++) {
      if (Math.abs(Number(x.toFixed(d)) - x) <= 1e-12 * Math.max(1, Math.abs(x))) return d;
    }
    return 20;
  }

  // One unit and one number of decimals for every tick on an axis, chosen so that no tick
  // loses the digits that tell it from its neighbours.
  function axisTickFormatter(tickValues) {
    const maxAbs = Math.max(0, ...tickValues.map((v) => Math.abs(v)));
    const found = UNITS.find(([u]) => maxAbs >= u);
    const unit = found ? found[0] : 1;
    const suffix = found ? found[1] : "";
    let decimals = 0;
    for (const v of tickValues) {
      if (v === 0) continue;
      decimals = Math.max(decimals, decimalsOf(Number((v / unit).toPrecision(3))));
    }
    // The axis step can need more digits than 3 significant figures (1.200G, 1.205G, ...).
    // Use the most common gap between ticks, so an uneven end tick does not set it.
    const sorted = [...tickValues].sort((a, b) => a - b);
    const gaps = new Map();
    for (let i = 1; i < sorted.length; i++) {
      const g = Number(((sorted[i] - sorted[i - 1]) / unit).toPrecision(12));
      if (g > 0) gaps.set(g, (gaps.get(g) || 0) + 1);
    }
    let step = null;
    for (const [g, n] of gaps) if (step == null || n > gaps.get(step) || (n === gaps.get(step) && g < step)) step = g;
    if (step != null) decimals = Math.max(decimals, decimalsOf(step));
    return (v) => (v === 0 ? "0" : (v / unit).toFixed(decimals) + suffix);
  }

  function selectionLabel(sel) {
    const vals = (set) => (set && set.size ? [...set].sort((a, b) => a - b) : null);
    const parts = [];
    const add = (set, label) => {
      const v = vals(set);
      if (v) parts.push(v.map(label).join("/"));
    };
    add(sel.refine, (v) => `+${v}`);
    add(sel.enchant, (v) => (v ? "エンチャあり" : "エンチャなし"));
    add(sel.grade, (v) => (v ? `★${v}` : "超越なし"));
    add(sel.card, (v) => (v ? "カードあり" : "カードなし"));
    return parts.length ? parts.join("・") : "すべて";
  }

  function hoursSince(nowMs, iso) {
    if (!iso) return Infinity;
    return (nowMs - Date.parse(iso)) / 3600000;
  }

  // Order of the item list (#18). entries: {id, name, order, change}; change is the 7-day line's % change
  // over 7 days, or null. "moved" puts the biggest absolute change first and unknown changes last.
  function sortItems(entries, mode) {
    const byOrder = (a, b) => a.order - b.order;
    const cmp = {
      name: (a, b) => a.name.localeCompare(b.name, "ja") || byOrder(a, b),
      moved: (a, b) => {
        if (a.change == null || b.change == null) return (a.change == null) - (b.change == null) || byOrder(a, b);
        return Math.abs(b.change) - Math.abs(a.change) || byOrder(a, b);
      },
    }[mode] || byOrder;
    return [...entries].sort(cmp).map((e) => e.id);
  }

  // The id `delta` (+1 or -1) away from currentId in ids, wrapping at the ends; from an end when
  // currentId is not in ids; null when ids is empty.
  function stepItem(ids, currentId, delta) {
    if (!ids.length) return null;
    const i = ids.indexOf(currentId);
    if (i < 0) return delta > 0 ? ids[0] : ids[ids.length - 1];
    return ids[(i + delta + ids.length) % ids.length];
  }

  const api = {
    I, filterTrades, dailyStats, hoursSince, linePrice, quantile, dateRange, addDays,
    rollingMedian, rollingBand, trendChange, bandPosition, axisRange, topCombos, summarize,
    compactNumber, axisTickFormatter, selectionLabel, sortItems, stepItem,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof window !== "undefined") window.ROAgg = api;
})(this);
