// Dashboard: tiles for every item + the detail of one selected item.
// Depends on Chart.js (CDN) and ROAgg (aggregate.js). All calculations live in ROAgg.
(function () {
  "use strict";
  const data = JSON.parse(document.getElementById("data").textContent);
  const I = ROAgg.I;
  const N = ROAgg.compactNumber;
  const VIEWS = {
    short: { label: "短期", days: 14, lines: [3, 7] },
    long: { label: "中長期", days: 90, lines: [7, 28] },
  };
  // One colour per line length, whatever the view (spec §7).
  const LINE_COLOR = { 3: "rgb(130,80,223)", 7: "rgb(9,105,218)", 28: "rgb(219,109,40)" };
  const FAINT = "rgba(150,150,150,0.35)";
  const BAND = "rgba(9,105,218,0.13)";
  const KIND_LABEL = { error: "取得失敗", possible_gap: "欠落の可能性", ambiguous_boundary: "境界があいまい" };
  const POSITION = {
    below: ["普段の帯より下", "lo"],
    lower: ["帯の中・下半分", "mid"],
    upper: ["帯の中・上半分", "mid"],
    above: ["普段の帯より上", "hi"],
  };
  const CARD_STATUS_LABEL = { pending: "未確認", fetch_failed: "取得失敗・次回再確認", not_found: "カードが見つからない", no_trades: "カードの取引なし", invalid: "カードの相場が単価以上" };
  const GROUPS = [
    ["refine", "精錬", I.refine, (v) => `+${v}`],
    ["enchant", "エンチャ", I.enchant, (v) => (v ? "あり" : "なし")],
    ["grade", "超越", I.grade, (v) => (v ? `★${v}` : "なし")],
    ["card", "カード", I.card, (v) => (v ? "あり" : "なし")],
  ];

  function el(tag, attrs, ...children) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    }
    for (const c of children) if (c != null) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return e;
  }
  const zeny = (v) => Math.round(v).toLocaleString("ja-JP") + "z"; // exact value (tooltips)
  const pct = (x) => `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(1)}%`;
  const when = (iso) => iso.slice(5, 16).replace("-", "/").replace("T", " ");
  const arrowClass = (a) => (a === "↑" ? "up" : a === "↓" ? "down" : "flat");

  // ---- per-item model -------------------------------------------------------
  const nowMs = Date.now();
  const stale = (iso) => ROAgg.hoursSince(nowMs, iso) > ROAgg.STALE_HOURS;
  const models = data.items.map((item) => {
    const distinct = (idx) => [...new Set(item.trades.map((t) => t[idx]))].sort((a, b) => a - b);
    const groups = GROUPS.map(([key, label, idx, fmt]) => ({ key, label, fmt, values: distinct(idx) })).filter((g) => g.values.length > 1);
    const combos = ROAgg.topCombos(item.trades);
    const filters = { refine: null, enchant: null, grade: null, card: null };
    if (combos.length > 1) {
      const top = combos[0];
      for (const [key, v] of [["refine", top.refine], ["enchant", top.enchant], ["grade", top.grade]]) {
        if (groups.some((g) => g.key === key)) filters[key] = new Set([v]);
      }
    }
    const failing = item.last_status === "error" || !item.last_success_at || stale(item.last_success_at);
    return {
      item, groups, combos, filters,
      historyStart: item.trades.length ? item.trades[0][I.date].slice(0, 10) : null,
      warn: failing ? "err" : item.problems.length ? "warn" : null,
    };
  });

  const state = { view: "short", selected: null, combosOpen: false };

  function selectedTrades(m) {
    return ROAgg.filterTrades(m.item.trades, { days: null, ...m.filters }, data.generated_at);
  }
  function viewDates() {
    const end = data.generated_at.slice(0, 10);
    return ROAgg.dateRange(ROAgg.addDays(end, -(VIEWS[state.view].days - 1)), end);
  }
  function lineText(n, l) {
    if (l.value == null) return l.missing === "history" && l.historyDays > 0 ? `データ ${l.historyDays} 日分（${n} 日分たまると表示）` : "データなし";
    return null;
  }

  // ---- header and fetch status ---------------------------------------------
  function renderTop() {
    const top = document.getElementById("top");
    top.textContent = "";
    const seg = el("div", { class: "seg" });
    for (const [key, v] of Object.entries(VIEWS)) {
      seg.append(el("button", {
        type: "button", class: key === state.view ? "on" : "",
        title: `直近 ${v.days} 日・${v.lines[0]} 日線と ${v.lines[1]} 日線`,
        onclick: () => { state.view = key; renderTop(); renderTiles(); renderDetail(); },
      }, v.label));
    }
    const genStale = stale(data.generated_at);
    const level = genStale || models.some((m) => m.warn === "err") ? "err" : models.some((m) => m.warn) ? "warn" : "ok";
    const h = ROAgg.hoursSince(nowMs, data.generated_at);
    const msg = genStale
      ? `● ${Math.floor(h)} 時間更新なし — 定期実行が止まっていないか確認してください`
      : level === "err" ? "● 取得に失敗しているアイテムがあります"
      : level === "warn" ? "● 直近 7 日に問題が記録されたアイテムがあります"
      : "● 全アイテム取得 OK";
    top.append(el("h1", {}, "RO 相場トラッカー"), seg, el("span", { class: `state ${level}` }, msg),
      el("span", { class: "muted" }, `更新 ${data.generated_at.slice(0, 16).replace("T", " ")}`));
    renderStatusDetail(level);
  }

  function renderStatusDetail(level) {
    const box = document.getElementById("status-detail");
    box.textContent = "";
    if (!data.items.length) return;
    const det = el("details", {}, el("summary", {}, "取得の状態"));
    if (level !== "ok") det.open = true;
    const table = el("table", {}, el("tr", {}, el("th", {}, "アイテム"), el("th", {}, "最終成功"), el("th", {}, "直近 7 日の問題")));
    for (const m of models) {
      const it = m.item;
      const last = it.last_success_at ? it.last_success_at.replace("T", " ") : "なし";
      const h = ROAgg.hoursSince(nowMs, it.last_success_at);
      const note = (it.last_status === "error" ? "（直近は失敗）" : "") + (it.last_success_at && stale(it.last_success_at) ? `（${Math.floor(h)} 時間更新なし）` : "");
      const probs = el("td");
      if (!it.problems.length) probs.append("なし");
      for (const p of it.problems.slice(0, 5)) {
        probs.append(el("div", { class: p.kind === "error" ? "err" : "warn" }, `${p.at.replace("T", " ")} ${KIND_LABEL[p.kind] || p.kind}${p.detail ? "（" + p.detail + "）" : ""}`));
      }
      if (it.problems.length > 5) probs.append(el("div", { class: "muted" }, `ほか ${it.problems.length - 5} 件`));
      table.append(el("tr", {}, el("td", {}, it.name), el("td", { class: note ? "err" : "" }, last + note), probs));
    }
    det.append(table);
    box.append(det);
  }

  // ---- tiles ----------------------------------------------------------------
  function sparkline(values) {
    const pts = values.map((v, i) => [i, v]).filter(([, v]) => v != null);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 200 36");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("class", "spark");
    if (pts.length < 2) return svg;
    const ys = pts.map(([, v]) => v);
    const lo = Math.min(...ys);
    const hi = Math.max(...ys);
    const x = (i) => (i / (values.length - 1)) * 200;
    const y = (v) => (hi === lo ? 18 : 32 - ((v - lo) / (hi - lo)) * 28);
    const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    line.setAttribute("points", pts.map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" "));
    line.setAttribute("stroke", LINE_COLOR[7]);
    svg.append(line);
    return svg;
  }

  function tileLine(n, l) {
    const missing = lineText(n, l);
    if (missing) return [el("span", {}, `${n}日線`), el("span", { class: "muted" }, missing)];
    const ch = l.change
      ? el("span", { class: arrowClass(l.change.arrow) }, ` ${l.change.arrow} ${pct(l.change.pct)}`)
      : el("span", { class: "muted" }, " 7日前 データなし");
    return [el("span", {}, `${n}日線`), el("span", {}, N(l.value), ch)];
  }

  function renderTiles() {
    const box = document.getElementById("tiles");
    box.textContent = "";
    if (!models.length) {
      box.append(el("p", {}, "まだデータがありません。fetch を実行してください。"));
      return;
    }
    const dates = viewDates();
    for (const m of models) {
      const it = m.item;
      const tile = el("button", {
        type: "button", class: "tile" + (it.item_id === state.selected ? " sel" : ""),
        "data-item": String(it.item_id), onclick: () => select(it.item_id),
      });
      tile.append(el("div", { class: "tname" }, m.warn ? el("span", { class: `mark ${m.warn}`, title: "取得の状態を確認" }, "⚠ ") : null, it.name));
      if (m.combos.length > 1) tile.append(el("div", { class: "tcombo" }, ROAgg.selectionLabel(m.filters)));
      const sel = selectedTrades(m);
      const s = ROAgg.summarize(sel, data.generated_at, m.historyStart);
      if (!s.latest) {
        tile.append(el("div", { class: "tempty" }, "データなし"));
        box.append(tile);
        continue;
      }
      tile.append(
        el("div", { class: "tprice" }, N(s.latest.price)),
        el("div", { class: "tsub" }, `直近 ${when(s.latest.log_date)}${s.latest.adjusted ? "（カード除外）" : ""}`),
        el("div", { class: "tlines" }, ...tileLine(7, s.line7), ...tileLine(28, s.line28)),
        sparkline(ROAgg.rollingMedian(sel, 7, dates, m.historyStart).map((p) => p.value))
      );
      if (s.band && s.band.position) {
        const [label, cls] = POSITION[s.band.position];
        tile.append(el("span", { class: `badge ${cls}` }, label));
      }
      box.append(tile);
    }
  }

  // ---- detail panel -----------------------------------------------------------
  let charts = [];

  function select(id) {
    state.selected = id;
    renderTiles();
    renderDetail();
    try {
      history.replaceState(null, "", `#item-${id}`);
    } catch (e) {
      // A browser that refuses this on file:// only loses the selection on reload.
    }
  }

  function chips(m) {
    const box = el("div", { class: "chips" });
    for (const g of m.groups) {
      const row = el("span", { class: "chipgroup" }, el("span", { class: "muted" }, g.label));
      for (const v of g.values) {
        const on = m.filters[g.key] && m.filters[g.key].has(v);
        row.append(el("button", {
          type: "button", class: "chip" + (on ? " on" : ""),
          onclick: () => {
            const set = new Set(m.filters[g.key] || []);
            set.has(v) ? set.delete(v) : set.add(v);
            m.filters[g.key] = set.size ? set : null;
            renderTiles();
            renderDetail();
          },
        }, g.fmt(v)));
      }
      box.append(row);
    }
    return box;
  }

  function statCard(label, value, extra) {
    return el("div", { class: "stat" }, el("div", { class: "l" }, label), el("div", { class: "v" }, value, extra || null));
  }

  function lineStat(n, l) {
    const missing = lineText(n, l);
    if (missing) return statCard(`${n} 日線`, el("span", { class: "muted small" }, missing));
    const ch = l.change
      ? el("span", { class: `small ${arrowClass(l.change.arrow)}` }, ` ${l.change.arrow} ${pct(l.change.pct)}`)
      : el("span", { class: "small muted" }, " 7日前 データなし");
    return statCard(`${n} 日線`, N(l.value), ch);
  }

  function comboTable(m) {
    if (m.combos.length <= 1) return null;
    const det = el("details", { class: "combos" }, el("summary", {}, `よく取引される組み合わせ（${m.combos.length} 行・全期間、カードの有無はまとめる）`));
    det.open = state.combosOpen;
    det.addEventListener("toggle", () => { state.combosOpen = det.open; });
    const table = el("table", {}, el("tr", {}, el("th", {}, "組み合わせ"), el("th", {}, "件数"), el("th", {}, "中央値")));
    for (const c of m.combos) {
      const label = ROAgg.selectionLabel({ refine: new Set([c.refine]), enchant: new Set([c.enchant]), grade: new Set([c.grade]), card: null });
      table.append(el("tr", {
        class: "combo", title: "押すとこの組み合わせに絞り込む",
        onclick: () => {
          for (const [key, v] of [["refine", c.refine], ["enchant", c.enchant], ["grade", c.grade]]) {
            if (m.groups.some((g) => g.key === key)) m.filters[key] = new Set([v]);
          }
          m.filters.card = null;
          renderTiles();
          renderDetail();
        },
      }, el("td", {}, label), el("td", {}, c.count), el("td", { title: zeny(c.median) }, N(c.median))));
    }
    det.append(table);
    return det;
  }

  function renderDetail() {
    const box = document.getElementById("detail");
    charts.forEach((c) => c.destroy());
    charts = [];
    box.textContent = "";
    const m = models.find((x) => x.item.item_id === state.selected);
    if (!m) return;
    const sel = selectedTrades(m);
    const s = ROAgg.summarize(sel, data.generated_at, m.historyStart);
    box.append(el("div", { class: "dhead" },
      el("h2", {}, `${m.item.name}`, el("span", { class: "muted small" }, `（ID ${m.item.item_id}）`)),
      s.short ? el("span", { class: "muted" }, `3 日線は 7 日線より ${pct(s.short.pct)}`) : null));
    if (m.groups.length) box.append(chips(m));
    const band = s.band ? `${N(s.band.q1)}〜${N(s.band.q3)}` : el("span", { class: "muted small" }, "データなし");
    box.append(el("div", { class: "stats" },
      statCard("直近", s.latest ? N(s.latest.price) : el("span", { class: "muted small" }, "データなし"),
        s.latest && s.latest.adjusted ? el("span", { class: "small muted" }, " カード除外") : null),
      lineStat(7, s.line7), lineStat(28, s.line28), statCard("普段の帯（7 日の 25〜75%）", band)));

    const v = VIEWS[state.view];
    const shown = ROAgg.filterTrades(sel, { days: v.days }, data.generated_at);
    if (!shown.length) {
      box.append(el("div", { class: "empty" }, "データなし"));
    } else if (typeof Chart === "undefined") {
      box.append(el("p", { class: "err" }, "Chart.js を読み込めませんでした（インターネット接続を確認してください）。"));
    } else {
      const mainBox = el("div", { class: "chart-main" }, el("canvas"));
      const countBox = el("div", { class: "chart-count" }, el("canvas"));
      box.append(mainBox, countBox);
      drawCharts(m, sel, shown, mainBox, countBox);
    }
    const combos = comboTable(m);
    if (combos) box.append(combos);
  }

  function drawCharts(m, sel, shown, mainBox, countBox) {
    const v = VIEWS[state.view];
    const dates = viewDates();
    const end = dates[dates.length - 1];
    const noon = (d) => Date.parse(d + "T12:00:00");
    const ys = shown.map((t) => ROAgg.linePrice(t) ?? t[I.unit]);
    const axis = ROAgg.axisRange(ys);
    const clamp = (y) => Math.min(axis.max, Math.max(axis.min, y));
    const point = (t) => {
      const y = ROAgg.linePrice(t) ?? t[I.unit];
      return { x: Date.parse(t[I.date]), y: clamp(y), real: y, t, out: y !== clamp(y) };
    };
    const kinds = [
      ["取引", (t) => !t[I.card], "rgba(255,99,132,0.55)"],
      ["カード除外価格", (t) => t[I.card] && ROAgg.linePrice(t) != null, "rgba(26,127,55,0.85)"],
      ["カード付き（除外価格なし）", (t) => t[I.card] && ROAgg.linePrice(t) == null, "rgba(140,140,140,0.85)"],
    ];
    const scatter = kinds
      .map(([label, pick, color]) => {
        const pts = shown.filter(pick).map(point);
        return {
          type: "scatter", label, data: pts, backgroundColor: color, borderColor: color,
          pointRadius: pts.map((p) => (p.out ? 4 : 2.5)),
          pointStyle: pts.map((p) => (p.out ? "triangle" : "circle")),
        };
      })
      .filter((d) => d.data.length);
    const band = ROAgg.rollingBand(sel, 7, dates);
    const bandPt = (b, q) => ({ x: noon(b.date), y: b[q] == null ? null : clamp(b[q]), real: b[q] });
    const lineSets = v.lines.map((n) => {
      const r = ROAgg.rollingMedian(sel, n, dates, m.historyStart);
      const color = LINE_COLOR[n];
      return {
        type: "line", label: `${n} 日線`, borderColor: color, backgroundColor: color, borderWidth: 2.5, spanGaps: false,
        data: r.map((p) => ({ x: noon(p.date), y: p.value == null ? null : clamp(p.value), real: p.value, n: p.n })),
        pointRadius: 2.5,
        pointBackgroundColor: r.map((p) => (p.faint ? FAINT : color)),
        pointBorderColor: r.map((p) => (p.faint ? FAINT : color)),
      };
    });
    const fg = getComputedStyle(document.body).color;
    const grid = getComputedStyle(document.documentElement).getPropertyValue("--line").trim() || "#d0d7de";
    const tickFont = { size: 13 };
    charts.push(new Chart(mainBox.querySelector("canvas"), {
      data: {
        datasets: [
          { type: "line", label: "帯下", data: band.map((b) => bandPt(b, "q1")), borderWidth: 0, pointRadius: 0, borderColor: BAND },
          { type: "line", label: "普段の帯（7 日の 25〜75%）", data: band.map((b) => bandPt(b, "q3")), borderWidth: 0, pointRadius: 0, borderColor: BAND, backgroundColor: BAND, fill: "-1" },
          ...lineSets,
          ...scatter,
        ],
      },
      options: {
        animation: false,
        maintainAspectRatio: false,
        interaction: { mode: "nearest", intersect: false },
        scales: {
          x: {
            type: "linear", min: noon(dates[0]) - 43200000, max: noon(end) + 43200000,
            ticks: { color: fg, font: tickFont, callback: (ms) => { const d = new Date(ms); return `${d.getMonth() + 1}/${d.getDate()}`; } },
            grid: { color: grid },
          },
          y: {
            min: axis.min, max: axis.max,
            // No ticks at the uneven axisRange ends: every drawn tick is a multiple of one step (plan Task 2).
            ticks: {
              includeBounds: false, color: fg, font: tickFont,
              callback: (value, index, ticks) => ROAgg.axisTickFormatter(ticks.map((t) => t.value))(value),
            },
            grid: { color: grid },
          },
        },
        plugins: {
          legend: { labels: { color: fg, font: { size: 13 }, filter: (l) => l.text !== "帯下" } },
          tooltip: {
            filter: (ctx) => ctx.dataset.label !== "帯下",
            callbacks: {
              title: (ctx) => {
                const r = ctx[0].raw;
                return r.t ? r.t[I.date].replace("T", " ") : new Date(r.x).toLocaleDateString("ja-JP");
              },
              label: (ctx) => {
                const r = ctx.raw;
                if (r.t) {
                  const t = r.t;
                  const extra = [t[I.refine] ? `+${t[I.refine]}` : "", t[I.enchant] ? "エンチャあり" : "", t[I.grade] ? `★${t[I.grade]}` : ""].filter(Boolean).join(" ");
                  let s = `${zeny(r.real)} ×${t[I.count]}${extra ? " " + extra : ""}`;
                  if (t[I.card]) s += ROAgg.linePrice(t) != null ? `（単価 ${zeny(t[I.unit])} − カード）` : `（カード付き・除外価格なし: ${CARD_STATUS_LABEL[t[I.status]] || t[I.status]}）`;
                  return s;
                }
                if (r.real == null) return null;
                return `${ctx.dataset.label} ${zeny(r.real)}${r.n != null ? `（${r.n} 件）` : ""}`;
              },
            },
          },
        },
      },
    }));
    const perDay = new Map(dates.map((d) => [d, 0]));
    for (const t of shown) {
      const d = t[I.date].slice(0, 10);
      if (perDay.has(d)) perDay.set(d, perDay.get(d) + 1);
    }
    charts.push(new Chart(countBox.querySelector("canvas"), {
      type: "bar",
      data: { labels: dates.map((d) => d.slice(5).replace("-", "/")), datasets: [{ label: "取引件数", data: [...perDay.values()], backgroundColor: "rgba(120,120,120,0.5)" }] },
      options: {
        animation: false, maintainAspectRatio: false, plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: fg, font: tickFont }, grid: { display: false } },
          y: { beginAtZero: true, ticks: { precision: 0, color: fg, font: tickFont }, grid: { color: grid } },
        },
      },
    }));
  }

  // ---- start ------------------------------------------------------------------
  const fromHash = /^#item-(\d+)$/.exec(location.hash);
  const wanted = fromHash ? Number(fromHash[1]) : null;
  state.selected = models.some((m) => m.item.item_id === wanted) ? wanted : models.length ? models[0].item.item_id : null;
  renderTop();
  renderTiles();
  renderDetail();
})();
