// Renders the report from the embedded JSON. Depends on Chart.js (CDN) and ROAgg (aggregate.js).
(function () {
  "use strict";
  const data = JSON.parse(document.getElementById("data").textContent);
  const PERIODS = [["14日", 14], ["30日", 30], ["90日", 90], ["全期間", null]];
  const KIND_LABEL = { error: "取得失敗", possible_gap: "欠落の可能性", ambiguous_boundary: "境界があいまい" };
  const GRADE_LABEL = ["なし", "★1", "★2", "★3", "★4"];
  let period = 30;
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
    nav.append(el("span", { class: "muted" }, "期間: "));
    for (const [label, days] of PERIODS) {
      const b = el("button", { type: "button" }, label);
      if (days === period) b.classList.add("active");
      b.addEventListener("click", () => {
        period = days;
        nav.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
        views.forEach((v) => v.update());
      });
      nav.append(b);
    }
  }

  function checkboxGroup(legend, values, labelOf, onChange) {
    const fs = el("fieldset", {}, el("legend", {}, legend));
    const selected = new Set();
    for (const v of values) {
      const cb = el("input", { type: "checkbox", value: String(v) });
      cb.addEventListener("change", () => {
        cb.checked ? selected.add(v) : selected.delete(v);
        onChange();
      });
      fs.append(el("label", {}, cb, labelOf(v)));
    }
    return { node: fs, get: () => (selected.size ? selected : null) };
  }

  function distinct(trades, idx) {
    return [...new Set(trades.map((t) => t[idx]))].sort((a, b) => a - b);
  }

  function renderItem(item) {
    const section = el("section", { class: "item" }, el("h2", {}, `${item.name}（ID ${item.item_id}）`));
    const filters = el("div", { class: "filters" });
    const groups = {};
    const update = () => view.update();
    const refines = distinct(item.trades, 3);
    const cards = distinct(item.trades, 4);
    const grades = distinct(item.trades, 5);
    if (refines.length > 1) groups.refine = checkboxGroup("精錬値", refines, (v) => `+${v}`, update);
    if (cards.length > 1) groups.card = checkboxGroup("カード", cards, (v) => (v ? "あり" : "なし"), update);
    if (grades.length > 1) groups.grade = checkboxGroup("超越段階", grades, (v) => GRADE_LABEL[v] || `★${v}`, update);
    Object.values(groups).forEach((g) => filters.append(g.node));
    const summary = el("div", { class: "summary" });
    const mainBox = el("div", { class: "chart-main" }, el("canvas"));
    const countBox = el("div", { class: "chart-count" }, el("canvas"));
    const empty = el("div", { class: "empty" }, "データなし");
    section.append(filters, summary, mainBox, countBox, empty);
    document.getElementById("items").append(section);

    let mainChart = null;
    let countChart = null;
    const view = {
      update() {
        const opts = {
          days: period,
          refine: groups.refine ? groups.refine.get() : null,
          card: groups.card ? groups.card.get() : null,
          grade: groups.grade ? groups.grade.get() : null,
        };
        const trades = ROAgg.filterTrades(item.trades, opts, data.generated_at);
        const days = ROAgg.dailyStats(trades);
        const has = trades.length > 0;
        mainBox.hidden = countBox.hidden = !has;
        empty.hidden = has;
        summary.textContent = "";
        if (mainChart) mainChart.destroy();
        if (countChart) countChart.destroy();
        mainChart = countChart = null;
        if (!has) return;
        const last = trades[trades.length - 1];
        const sorted = trades.map((t) => t[1]).sort((a, b) => a - b);
        summary.textContent = `取引 ${trades.length} 件・期間の中央値 ${zeny(sorted[Math.floor((sorted.length - 1) / 2)])}・最安 ${zeny(sorted[0])}・直近 ${zeny(last[1])}（${last[0].replace("T", " ")}）`;
        const noon = (d) => Date.parse(d.date + "T12:00:00");
        mainChart = new Chart(mainBox.querySelector("canvas"), {
          data: {
            datasets: [
              { type: "line", label: "最低", data: days.map((d) => ({ x: noon(d), y: d.min })), borderWidth: 0, pointRadius: 0, borderColor: "rgba(54,162,235,0.2)" },
              { type: "line", label: "最高", data: days.map((d) => ({ x: noon(d), y: d.max })), borderWidth: 0, pointRadius: 0, borderColor: "rgba(54,162,235,0.2)", backgroundColor: "rgba(54,162,235,0.15)", fill: "-1" },
              { type: "line", label: "中央値", data: days.map((d) => ({ x: noon(d), y: d.median })), borderColor: "rgb(54,162,235)", backgroundColor: "rgb(54,162,235)", borderWidth: 2, pointRadius: 2 },
              { type: "scatter", label: "取引", data: trades.map((t) => ({ x: Date.parse(t[0]), y: t[1], t })), backgroundColor: "rgba(255,99,132,0.45)", pointRadius: 2 },
            ],
          },
          options: {
            animation: false,
            maintainAspectRatio: false,
            interaction: { mode: "nearest", intersect: false },
            scales: {
              x: { type: "linear", ticks: { callback: fmtTime } },
              y: { ticks: { callback: shortZeny } },
            },
            plugins: {
              legend: { labels: { filter: (l) => l.text !== "最低" } },
              tooltip: {
                callbacks: {
                  title: (ctx) => {
                    const r = ctx[0].raw;
                    return r.t ? r.t[0].replace("T", " ") : new Date(r.x).toLocaleDateString("ja-JP");
                  },
                  label: (ctx) => {
                    const r = ctx.raw;
                    if (r.t) {
                      const extra = [r.t[3] ? `+${r.t[3]}` : "", r.t[4] ? "カードあり" : "", r.t[5] ? GRADE_LABEL[r.t[5]] : ""].filter(Boolean).join(" ");
                      return `${zeny(r.y)} ×${r.t[2]}${extra ? " " + extra : ""}`;
                    }
                    return `${ctx.dataset.label} ${zeny(r.y)}`;
                  },
                },
              },
            },
          },
        });
        countChart = new Chart(countBox.querySelector("canvas"), {
          type: "bar",
          data: { labels: days.map((d) => d.date.slice(5)), datasets: [{ label: "取引件数", data: days.map((d) => d.count), backgroundColor: "rgba(120,120,120,0.5)" }] },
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
