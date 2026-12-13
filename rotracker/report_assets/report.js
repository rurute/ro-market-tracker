// Renders the report from the embedded JSON. Depends on Chart.js (CDN) and ROAgg (aggregate.js).
(function () {
  "use strict";
  const data = JSON.parse(document.getElementById("data").textContent);
  const VIEWS = {
    short: { label: "短期", days: 14, lines: [3, 7] },
    long: { label: "中長期", days: 90, lines: [7, 28] },
  };
  const LINE_COLORS = ["rgb(54,162,235)", "rgb(255,159,64)"];
  const FAINT = "rgba(150,150,150,0.35)";
  const BAND = "rgba(54,162,235,0.15)";
  const CARD_STATUS_LABEL = { pending: "未確認", fetch_failed: "取得失敗・次回再確認", not_found: "カードが見つからない", no_trades: "カードの取引なし", invalid: "カードの相場が単価以上" };
  const KIND_LABEL = { error: "取得失敗", possible_gap: "欠落の可能性", ambiguous_boundary: "境界があいまい" };
  const GRADE_LABEL = ["なし", "★1", "★2", "★3", "★4"];
  let viewKey = "short";
  const views = [];

  function el(tag, attrs, ...children) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v;
      else e.setAttribute(k, v);
    }
    for (const c of children) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return e;
  }

  function zeny(v) {
    return Math.round(v).toLocaleString("ja-JP") + "z";
  }

  function shortZeny(v) {
    if (v >= 1e8) return (v / 1e8).toLocaleString("ja-JP", { maximumFractionDigits: 2 }) + "億";
    if (v >= 1e4) return (v / 1e4).toLocaleString("ja-JP", { maximumFractionDigits: 1 }) + "万";
    return String(v);
  }

  function fmtTime(ms) {
    const d = new Date(ms);
    return `${d.getMonth() + 1}/${d.getDate()}`;
  }

  function renderStatus() {
    const header = document.getElementById("status");
    const now = Date.now();
    const staleNote = (iso) => {
      const h = ROAgg.hoursSince(now, iso);
      return h > ROAgg.STALE_HOURS ? (h === Infinity ? "（成功なし）" : `（${Math.floor(h)} 時間更新なし）`) : "";
    };
    const genStale = staleNote(data.generated_at);
    header.append(
      el("h1", {}, "RO 相場トラッカー"),
      el("div", { class: genStale ? "err" : "muted" }, `生成: ${data.generated_at.replace("T", " ")}${genStale}${genStale ? " — 定期実行が止まっていないか確認してください" : ""}`)
    );
    if (!data.items.length) {
      header.append(el("p", {}, "まだデータがありません。fetch を実行してください。"));
      return;
    }
    const table = el("table");
    table.append(el("tr", {}, el("th", {}, "アイテム"), el("th", {}, "最終成功"), el("th", {}, "直近7日の問題")));
    for (const item of data.items) {
      const last = item.last_success_at ? item.last_success_at.replace("T", " ") : "なし";
      const stale = item.last_success_at ? staleNote(item.last_success_at) : "";
      const bad = item.last_status === "error" || stale;
      const lastCell = el("td", { class: bad ? "err" : "" }, last + (item.last_status === "error" ? "（直近は失敗）" : "") + stale);
      const probs = el("td");
      if (!item.problems.length) probs.append("なし");
      for (const p of item.problems.slice(0, 5)) {
        probs.append(el("div", { class: p.kind === "error" ? "err" : "warn" }, `${p.at.replace("T", " ")} ${KIND_LABEL[p.kind] || p.kind}${p.detail ? "（" + p.detail + "）" : ""}`));
      }
      if (item.problems.length > 5) probs.append(el("div", { class: "muted" }, `ほか ${item.problems.length - 5} 件`));
      table.append(el("tr", {}, el("td", {}, item.name), lastCell, probs));
    }
    header.append(table);
  }

  function renderPeriod() {
    const nav = document.getElementById("period");
    nav.append(el("span", { class: "muted" }, "見方: "));
    for (const [key, v] of Object.entries(VIEWS)) {
      const b = el("button", { type: "button", title: `直近 ${v.days} 日・${v.lines[0]} 日線と ${v.lines[1]} 日線` }, v.label);
      if (key === viewKey) b.classList.add("active");
      b.addEventListener("click", () => {
        viewKey = key;
        nav.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
        views.forEach((v) => v.update());
      });
      nav.append(b);
    }
  }

  function checkboxGroup(legend, values, labelOf, onChange) {
    const fs = el("fieldset", {}, el("legend", {}, legend));
    const selected = new Set();
    const boxes = new Map();
    for (const v of values) {
      const cb = el("input", { type: "checkbox", value: String(v) });
      cb.addEventListener("change", () => {
        cb.checked ? selected.add(v) : selected.delete(v);
        onChange();
      });
      boxes.set(v, cb);
      fs.append(el("label", {}, cb, labelOf(v)));
    }
    return {
      node: fs,
      get: () => (selected.size ? selected : null),
      set(vals) {
        selected.clear();
        for (const [v, cb] of boxes) {
          cb.checked = vals.includes(v);
          if (cb.checked) selected.add(v);
        }
      },
    };
  }

  function distinct(trades, idx) {
    return [...new Set(trades.map((t) => t[idx]))].sort((a, b) => a - b);
  }

  const POSITION_LABEL = { below: "下", lower: "帯の中の下半分", upper: "帯の中の上半分", above: "上" };
  const pct = (x) => `${x >= 0 ? "+" : ""}${x.toFixed(1)}%`;
  const comboLabel = (c) => [`+${c.refine}`, c.enchant ? "エンチャあり" : "エンチャなし", c.grade ? GRADE_LABEL[c.grade] || `★${c.grade}` : "超越なし"].join("・");

  function lineText(n, l) {
    if (l.value == null) {
      return l.missing === "history"
        ? `${n} 日線: データ ${l.historyDays} 日分（${n} 日分たまると表示）`
        : `${n} 日線: データなし`;
    }
    const ch = l.change ? `7 日前比 ${l.change.arrow} ${pct(l.change.pct)}` : "7 日前比 データなし";
    return `${n} 日線: ${zeny(l.value)}（${ch}）`;
  }

  function renderSummary(box, s) {
    box.textContent = "";
    const rows = [];
    rows.push(s.latest
      ? `直近の取引: ${zeny(s.latest.price)}${s.latest.adjusted ? "（カード除外価格）" : ""}　${s.latest.log_date.replace("T", " ")}`
      : "直近の取引: データなし");
    rows.push(`${lineText(7, s.line7)}　／　${lineText(28, s.line28)}`);
    rows.push(s.short ? `短期: 3 日線は 7 日線より ${pct(s.short.pct)}` : "短期: データなし");
    rows.push(s.band
      ? `普段の価格帯（直近 7 日の 25〜75%）: ${zeny(s.band.q1)}〜${zeny(s.band.q3)}${s.band.position ? `　直近の取引は「${POSITION_LABEL[s.band.position]}」` : ""}`
      : "普段の価格帯: データなし");
    rows.forEach((r) => box.append(el("div", {}, r)));
  }

  function renderItem(item) {
    const I = ROAgg.I;
    const section = el("section", { class: "item" }, el("h2", {}, `${item.name}（ID ${item.item_id}）`));
    const filters = el("div", { class: "filters" });
    const groups = {};
    const update = () => view.update();
    const refines = distinct(item.trades, I.refine);
    const cards = distinct(item.trades, I.card);
    const enchants = distinct(item.trades, I.enchant);
    const grades = distinct(item.trades, I.grade);
    if (refines.length > 1) groups.refine = checkboxGroup("精錬値", refines, (v) => `+${v}`, update);
    if (cards.length > 1) groups.card = checkboxGroup("カード", cards, (v) => (v ? "あり" : "なし"), update);
    if (enchants.length > 1) groups.enchant = checkboxGroup("エンチャント", enchants, (v) => (v ? "あり" : "なし"), update);
    if (grades.length > 1) groups.grade = checkboxGroup("超越段階", grades, (v) => GRADE_LABEL[v] || `★${v}`, update);
    Object.values(groups).forEach((g) => filters.append(g.node));

    const combos = ROAgg.topCombos(item.trades);
    const historyStart = item.trades.length ? item.trades[0][I.date].slice(0, 10) : null;
    const comboBox = el("div", { class: "combos" });
    const selectCombo = (c) => {
      if (groups.refine) groups.refine.set([c.refine]);
      if (groups.enchant) groups.enchant.set([c.enchant]);
      if (groups.grade) groups.grade.set([c.grade]);
      if (groups.card) groups.card.set([]);
    };
    if (combos.length > 1) {
      const table = el("table");
      table.append(el("tr", {}, el("th", {}, "組み合わせ"), el("th", {}, "件数"), el("th", {}, "中央値")));
      for (const c of combos) {
        const tr = el("tr", { class: "combo", title: "押すとこの組み合わせに絞り込む" }, el("td", {}, comboLabel(c)), el("td", {}, c.count), el("td", {}, zeny(c.median)));
        tr.addEventListener("click", () => {
          selectCombo(c);
          update();
        });
        table.append(tr);
      }
      comboBox.append(el("div", { class: "muted" }, "よく取引される組み合わせ（全期間、カードの有無はまとめる）"), table);
      selectCombo(combos[0]);
    }

    const summary = el("div", { class: "summary" });
    const mainBox = el("div", { class: "chart-main" }, el("canvas"));
    const countBox = el("div", { class: "chart-count" }, el("canvas"));
    const empty = el("div", { class: "empty" }, "データなし");
    section.append(filters, comboBox, summary, mainBox, countBox, empty);
    document.getElementById("items").append(section);

    let mainChart = null;
    let countChart = null;
    const view = {
      update() {
        const v = VIEWS[viewKey];
        const opts = {
          days: null,
          refine: groups.refine ? groups.refine.get() : null,
          card: groups.card ? groups.card.get() : null,
          enchant: groups.enchant ? groups.enchant.get() : null,
          grade: groups.grade ? groups.grade.get() : null,
        };
        const selected = ROAgg.filterTrades(item.trades, opts, data.generated_at);
        renderSummary(summary, ROAgg.summarize(selected, data.generated_at, historyStart));
        const shown = ROAgg.filterTrades(selected, { days: v.days }, data.generated_at);
        const has = shown.length > 0;
        mainBox.hidden = countBox.hidden = !has;
        empty.hidden = has;
        if (mainChart) mainChart.destroy();
        if (countChart) countChart.destroy();
        mainChart = countChart = null;
        if (!has) return;

        const end = data.generated_at.slice(0, 10);
        const dates = ROAgg.dateRange(ROAgg.addDays(end, -(v.days - 1)), end);
        const noon = (d) => Date.parse(d + "T12:00:00");
        const ys = shown.map((t) => ROAgg.linePrice(t) ?? t[I.unit]);
        const axis = ROAgg.axisRange(ys);
        const clamp = (y) => Math.min(axis.max, Math.max(axis.min, y));
        const point = (t) => {
          const y = ROAgg.linePrice(t) ?? t[I.unit];
          return { x: Date.parse(t[I.date]), y: clamp(y), real: y, t, out: y !== clamp(y) };
        };
        const kinds = [
          ["取引", (t) => !t[I.card], "rgba(255,99,132,0.5)"],
          ["カード除外価格", (t) => t[I.card] && ROAgg.linePrice(t) != null, "rgba(75,192,92,0.8)"],
          ["カード付き（除外価格なし）", (t) => t[I.card] && ROAgg.linePrice(t) == null, "rgba(150,150,150,0.8)"],
        ];
        const scatter = kinds
          .map(([label, pick, color]) => {
            const pts = shown.filter(pick).map(point);
            return {
              type: "scatter", label, data: pts, backgroundColor: color, borderColor: color,
              pointRadius: pts.map((p) => (p.out ? 4 : 2)),
              pointStyle: pts.map((p) => (p.out ? "triangle" : "circle")),
            };
          })
          .filter((d) => d.data.length);
        const band = ROAgg.rollingBand(selected, 7, dates);
        const lineSets = v.lines.map((n, i) => {
          const r = ROAgg.rollingMedian(selected, n, dates, historyStart);
          const color = LINE_COLORS[i];
          return {
            type: "line", label: `${n} 日線`, borderColor: color, backgroundColor: color, borderWidth: 2, spanGaps: false,
            data: r.map((p) => ({ x: noon(p.date), y: p.value == null ? null : clamp(p.value), real: p.value, n: p.n })),
            pointRadius: 2,
            pointBackgroundColor: r.map((p) => (p.faint ? FAINT : color)),
            pointBorderColor: r.map((p) => (p.faint ? FAINT : color)),
          };
        });
        mainChart = new Chart(mainBox.querySelector("canvas"), {
          data: {
            datasets: [
              { type: "line", label: "帯下", data: band.map((b) => ({ x: noon(b.date), y: b.q1 == null ? null : clamp(b.q1) })), borderWidth: 0, pointRadius: 0, borderColor: BAND },
              { type: "line", label: "普段の価格帯（7 日の 25〜75%）", data: band.map((b) => ({ x: noon(b.date), y: b.q3 == null ? null : clamp(b.q3) })), borderWidth: 0, pointRadius: 0, borderColor: BAND, backgroundColor: BAND, fill: "-1" },
              ...lineSets,
              ...scatter,
            ],
          },
          options: {
            animation: false,
            maintainAspectRatio: false,
            interaction: { mode: "nearest", intersect: false },
            scales: {
              x: { type: "linear", min: noon(dates[0]) - 43200000, max: noon(end) + 43200000, ticks: { callback: fmtTime } },
              y: { min: axis.min, max: axis.max, ticks: { callback: shortZeny } },
            },
            plugins: {
              legend: { labels: { filter: (l) => l.text !== "帯下" } },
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
                      const extra = [t[I.refine] ? `+${t[I.refine]}` : "", t[I.enchant] ? "エンチャあり" : "", t[I.grade] ? GRADE_LABEL[t[I.grade]] : ""].filter(Boolean).join(" ");
                      let s = `${zeny(r.real)} ×${t[I.count]}${extra ? " " + extra : ""}`;
                      if (t[I.card]) s += ROAgg.linePrice(t) != null ? `（単価 ${zeny(t[I.unit])} − カード）` : `（カード付き・除外価格なし: ${CARD_STATUS_LABEL[t[I.status]] || t[I.status]}）`;
                      return s;
                    }
                    if (r.real !== undefined) return `${ctx.dataset.label} ${zeny(r.real)}（${r.n} 件）`;
                    return `${ctx.dataset.label} ${zeny(r.y)}`;
                  },
                },
              },
            },
          },
        });
        const perDay = new Map(dates.map((d) => [d, 0]));
        for (const t of shown) {
          const d = t[I.date].slice(0, 10);
          if (perDay.has(d)) perDay.set(d, perDay.get(d) + 1);
        }
        countChart = new Chart(countBox.querySelector("canvas"), {
          type: "bar",
          data: { labels: dates.map((d) => d.slice(5)), datasets: [{ label: "取引件数", data: [...perDay.values()], backgroundColor: "rgba(120,120,120,0.5)" }] },
          options: { animation: false, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
        });
      },
    };
    views.push(view);
    view.update();
  }

  renderStatus();
  if (typeof Chart === "undefined") {
    document.getElementById("items").append(el("p", { class: "err" }, "Chart.js を読み込めませんでした（インターネット接続を確認してください）。"));
    return;
  }
  renderPeriod();
  data.items.forEach(renderItem);
})();
