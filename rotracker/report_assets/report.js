// Dashboard: tiles for every item + the detail of one selected item, read from the local server's API.
// Depends on Chart.js (bundled) and ROAgg (aggregate.js). All calculations live in ROAgg.
(function () {
  "use strict";
  let data = null; // /api/dashboard: generated_at, job_last_run_at, job_stale, schedule_hint, items
  const I = ROAgg.I;
  const N = ROAgg.compactNumber;
  const VIEWS = {
    short: { label: "短期", days: 14, lines: [3, 7], tickDays: 2 },
    long: { label: "中長期", days: 90, lines: [7, 28], tickDays: 14 },
  };
  const SPARK_DAYS = 14; // tile sparklines: fixed, not tied to the detail chart's period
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
  const CARD_STATUS_LABEL = { pending: "未確認", fetch_failed: "取得失敗・次回再確認", not_found: "カードが見つからない", no_trades: "カードの取引なし", invalid: "カードの価格が単価以上" };
  const GROUPS = [
    ["refine", "精錬", I.refine, (v) => `+${v}`],
    ["enchant", "エンチャ", I.enchant, (v) => (v ? "あり" : "なし")],
    ["grade", "超越", I.grade, (v) => (v ? `★${v}` : "なし")],
    ["card", "カード", I.card, (v) => (v ? "あり" : "なし")],
  ];
  // Screen copy (spec §2, plan Global Constraints).
  const T = {
    tracking: "追跡中",
    paused: "停止中",
    add: "＋追加",
    cached: "7 日以内に検索済み（公式には問い合わせていません）",
    notFound: "見つかりません",
    tooShort: "2 文字以上で検索してください",
    searchFailed: "検索に失敗しました。少し待ってからもう一度",
    crowded: "混み合っています。少し待ってからもう一度",
    busy: "別の取得の途中です",
    updating: "更新中…",
    confirmStop: "追跡をやめますか？ データは残り、もう一度検索して追加すれば履歴ごと戻ります",
    pausedDetail: "停止中・一覧のアイテムを押すと再開",
    loadFailed: "データを読み込めませんでした。サーバーが動いているか確認してください",
    removed: "このアイテムは外されています。検索から追加してください",
    addFirst: "検索から追加してください",
    addOrResume: "検索から追加するか、停止中のアイテムを押して再開してください",
    neverFetched: "まだ取得していません",
    gapWarn: "取引が抜けたかもしれないアイテムがあります",
    ackGaps: "確認した",
    ackFailed: "確認したことを保存できませんでした",
    jobStale: "定期実行が止まっていないか確認してください",
    scheduleHint: "定期実行が 3 時間ごとのままかもしれません。定期取得の登録を確かめてください",
    scheduleHintApp: "定期実行が 3 時間ごとのままかもしれません。設定で、タスクスケジューラを選び直してください",
    manualOnly: "定期取得: アプリを開いている間だけ",
    settings: "設定",
    autostart: "PC の起動時に開く",
    openDataDir: "データの場所を開く",
    switchFailed: "設定を変えられませんでした",
    checkUpdate: "更新を確認",
    restartUpdate: "再起動して更新",
    openPage: "ダウンロードのページを開く",
    upToDate: "最新です",
    checking: "確認しています…",
    downloading: (p) => `ダウンロードしています… ${p}%`,
    updReady: (v) => `更新の準備ができました v${v}`,
    updNotify: (v) => `新しい版 v${v} があります`,
    openGithub: "GitHub のページを開く",
    openRotool: "RO 公式ツールを開く",
    openFailed: "開けませんでした",
  };
  const MODE_OPTIONS = [
    ["tray", "トレイ常駐", "窓を閉じてもトレイに残って取得を続けます"],
    ["scheduler", "タスクスケジューラ", "アプリを閉じていても Windows が取得を続けます"],
    ["manual", "開いている間だけ", "窓を閉じるとアプリも終わり、次に開くまで取得しません"],
  ];
  // Same wording as the README: the hourly run only fetches the items whose next time has come.
  const MODE_NOTE = "取得するかどうかを 1 時間ごとに確かめ、次の取得の時刻が来たアイテムだけを取得します（間隔はアイテムごとに 3〜6 時間）";
  // Same notice as the README's 注意; the MIT licence does not cover the trade data.
  const ABOUT_LINES = [
    "© 2026 rurute · MIT License",
    "個人が作った非公式のツールです。ガンホー・オンライン・エンターテイメント株式会社とは関係ありません。",
    "取引データの出どころ: RO 公式ツール（データの権利は運営会社にあります。個人での利用にとどめてください）",
  ];
  const NOTE_TEXT = { busy: T.busy, crowded: T.crowded };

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
  // The settings button's gear, drawn here: the "⚙" character depends on the font and does not read as a gear in WebView2.
  function gearIcon() {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: "18", height: "18", fill: "currentColor", "aria-hidden": "true" })) svg.setAttribute(k, v);
    for (let i = 0; i < 8; i++) {
      const t = document.createElementNS(NS, "rect");
      for (const [k, v] of Object.entries({ x: "10", y: "1.5", width: "4", height: "5", rx: "1", transform: `rotate(${i * 45} 12 12)` })) t.setAttribute(k, v);
      svg.append(t);
    }
    const body = document.createElementNS(NS, "path"); // ring: outer r=7.5, hole r=3
    body.setAttribute("fill-rule", "evenodd");
    body.setAttribute("d", "M12 4.5a7.5 7.5 0 1 0 0 15a7.5 7.5 0 1 0 0-15zM12 9a3 3 0 1 1 0 6a3 3 0 1 1 0-6z");
    svg.append(body);
    return svg;
  }
  const zeny = (v) => Math.round(v).toLocaleString("ja-JP") + "z"; // exact value (tooltips)
  const pct = (x) => `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(1)}%`;
  const when = (iso) => iso.slice(5, 16).replace("-", "/").replace("T", " ");
  const monthDay = (iso) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;
  const arrowClass = (a) => (a === "↑" ? "up" : a === "↓" ? "down" : "flat");

  // Every call carries the header the server requires for POST and search (spec §4).
  async function api(path, opts) {
    const o = opts || {};
    const init = { method: o.method || "GET", headers: { "X-RO-Tracker": "1" } };
    if (o.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(o.body);
    }
    const res = await fetch(path, init);
    let body = null;
    try {
      body = await res.json();
    } catch (e) {
      // A body that is not JSON leaves only the status code to go on.
    }
    return { ok: res.ok, status: res.status, body };
  }

  // ---- per-item model -------------------------------------------------------
  let models = [];
  // Items removed on this page: a late /open or add reply for them must not bring the tile back.
  const removedIds = new Set();

  // Not resolved yet: failures until the next success, gaps until acknowledged.
  const openFailures = (item) => item.problems.filter((p) => p.open && p.kind === "error");
  const openGaps = (item) => item.problems.filter((p) => p.open && p.kind !== "error");

  function buildModel(item, previous) {
    const distinct = (idx) => [...new Set(item.trades.map((t) => t[idx]))].sort((a, b) => a - b);
    const groups = GROUPS.map(([key, label, idx, fmt]) => ({ key, label, fmt, values: distinct(idx) })).filter((g) => g.values.length > 1);
    const combos = ROAgg.topCombos(item.trades);
    const filters = { refine: null, enchant: null, grade: null, card: null };
    if (previous && previous.item.trades.length) {
      // Keep what the person picked, as far as the new data still has those values.
      for (const g of groups) {
        const kept = previous.filters[g.key] ? [...previous.filters[g.key]].filter((v) => g.values.includes(v)) : [];
        filters[g.key] = kept.length ? new Set(kept) : null;
      }
    } else if (combos.length > 1) {
      const top = combos[0];
      for (const [key, v] of [["refine", top.refine], ["enchant", top.enchant], ["grade", top.grade]]) {
        if (groups.some((g) => g.key === key)) filters[key] = new Set([v]);
      }
    }
    return {
      item, groups, combos, filters,
      historyStart: item.trades.length ? item.trades[0][I.date].slice(0, 10) : null,
      // An open failure can exist without the alert: a run that failed before it reached the items table.
      warn: item.alert || openFailures(item).length ? "err" : openGaps(item).length ? "warn" : null,
      pending: false, // a request for this item is under way ("更新中…")
      note: null, // { text, cls } shown in the detail heading after a request
    };
  }
  const findModel = (id) => models.find((m) => m.item.item_id === id);
  const firstActive = () => models.find((m) => m.item.status === "active");

  // openId: the item in the popup (null: closed). lastId: the item opened last, marked in the list.
  // openerId: the item whose tile or row opened the popup; focus goes back to it on close.
  const state = { view: "short", openId: null, lastId: null, openerId: null, combosOpen: false, notice: null, loadError: false };

  function selectedTrades(m) {
    return ROAgg.filterTrades(m.item.trades, { days: null, ...m.filters }, data.generated_at);
  }
  function lastDays(days) {
    const end = data.generated_at.slice(0, 10);
    return ROAgg.dateRange(ROAgg.addDays(end, -(days - 1)), end);
  }
  function viewDates() {
    return lastDays(VIEWS[state.view].days);
  }
  function lineText(n, l) {
    if (l.value == null) return l.missing === "history" && l.historyDays > 0 ? `データ ${l.historyDays} 日分（${n} 日分たまると表示）` : "データなし";
    return null;
  }
  function renderAll() {
    renderTop();
    renderNotice();
    renderTiles();
    renderDetail();
  }

  // One line above the list: a failed load, an item removed elsewhere, or what to do with no items.
  function renderNotice() {
    const box = document.getElementById("notice");
    const text = state.loadError ? T.loadFailed
      : state.notice ? state.notice
      : !data ? null
      : !models.length ? T.addFirst
      : !firstActive() ? T.addOrResume
      : null;
    box.textContent = text || "";
    box.className = state.loadError || state.notice ? "err" : "muted";
    box.hidden = !text;
  }

  // ---- search -----------------------------------------------------------------
  const searchInput = el("input", { type: "search", placeholder: "アイテム名", "aria-label": "アイテム名で検索" });
  const searchDrop = el("div", { class: "drop", hidden: "" });
  const searchBox = el("form", {
    class: "search", role: "search",
    onsubmit: (e) => { e.preventDefault(); runSearch(searchInput.value); },
  }, searchInput, el("button", { type: "submit" }, "検索"), searchDrop);
  let searchSeq = 0;

  function showDrop(...rows) {
    searchDrop.textContent = "";
    searchDrop.append(...rows);
    searchDrop.hidden = false;
  }
  function hideDrop() {
    searchDrop.hidden = true;
  }
  searchInput.addEventListener("keydown", (e) => { if (e.key === "Escape") hideDrop(); });

  async function runSearch(raw) {
    const query = raw.normalize("NFKC").trim();
    const seq = ++searchSeq;
    if ([...query].length < 2) {
      showDrop(el("div", { class: "dmsg muted" }, T.tooShort));
      return;
    }
    showDrop(el("div", { class: "dmsg muted" }, "検索中…"));
    let r = null;
    try {
      r = await api(`/api/search?q=${encodeURIComponent(query)}`);
    } catch (e) {
      r = null;
    }
    if (seq !== searchSeq) return; // a newer search has replaced this one
    if (!r || !r.ok) {
      const text = r && r.status === 400 ? T.tooShort : r && r.status === 503 ? T.crowded : T.searchFailed;
      showDrop(el("div", { class: "dmsg err" }, text));
      return;
    }
    const cands = r.body.candidates || [];
    const rows = cands.map((c) => {
      const tag = c.status === "active" ? el("span", { class: "tag" }, T.tracking)
        : c.status === "paused" ? el("span", { class: "tag" }, T.paused)
        : el("span", { class: "tag plus" }, T.add);
      return el("button", { type: "button", class: "cand", onclick: () => pickCandidate(c) }, el("span", {}, c.name), tag);
    });
    if (!rows.length) rows.push(el("div", { class: "dmsg muted" }, T.notFound));
    if (r.body.cached) rows.push(el("div", { class: "dnote" }, T.cached));
    showDrop(...rows);
  }

  function pickCandidate(c) {
    hideDrop();
    if (c.status === "active" || c.status === "paused") {
      openPopup(c.item_id, { send: true });
    } else {
      addItem(c.item_id, c.name);
    }
  }

  // ---- talking to the server --------------------------------------------------
  // Only called when a person clicks a tile or a search candidate: never on load (spec §2).
  async function openItem(id) {
    const m = findModel(id);
    if (m && m.pending) return;
    if (m) {
      m.pending = true;
      m.note = null;
      renderDetail();
    }
    let r = null;
    try {
      r = await api(`/api/items/${id}/open`, { method: "POST" });
    } catch (e) {
      r = null;
    }
    applyItemResponse(id, r);
  }

  async function addItem(id, name) {
    let m = findModel(id);
    if (m && m.pending) return;
    if (!m) {
      // A tile at once, filled in when the server answers.
      m = buildModel({ item_id: id, name, trades: [], last_success_at: null, last_status: null, problems: [], status: "active", paused_at: null, overdue: false, alert: false });
      m.placeholder = true; // not on the server yet: if it never gets there, it was not "removed"
      models.push(m);
    }
    removedIds.delete(id); // adding again is the way back
    m.pending = true;
    m.note = null;
    openPopup(id, { send: false }); // the add request below is the open
    let r = null;
    try {
      r = await api("/api/items", { method: "POST", body: { item_id: id, name } });
    } catch (e) {
      r = null;
    }
    applyItemResponse(id, r);
  }

  // Response of /open or POST /api/items: {item, note}, or 409 when the item was removed.
  function applyItemResponse(id, r) {
    if (removedIds.has(id)) {
      renderAll();
      return;
    }
    // Removed elsewhere while the request ran: never a tile, same as a 409.
    if (r && r.ok && r.body.item.status === "removed") r = { ok: false, status: 409, body: null };
    const idx = models.findIndex((x) => x.item.item_id === id);
    if (r && r.ok) {
      const m = buildModel(r.body.item, idx >= 0 ? models[idx] : null);
      if (NOTE_TEXT[r.body.note]) m.note = { text: NOTE_TEXT[r.body.note], cls: "warn" };
      if (idx >= 0) models[idx] = m;
      else models.push(m);
    } else if (r && r.status === 409) {
      if (idx >= 0) models.splice(idx, 1);
      if (state.openId === id) {
        dropPopup();
        state.notice = T.removed;
      }
      if (state.lastId === id) state.lastId = null;
    } else if (idx >= 0) {
      models[idx].pending = false;
      models[idx].note = { text: (r && r.body && r.body.error) || "サーバーに接続できませんでした", cls: "err" };
    } else if (state.openId === id) {
      // Opened from search but not in this page's list, and the server did not answer: nothing to show.
      dropPopup();
      state.notice = (r && r.body && r.body.error) || "サーバーに接続できませんでした";
    }
    renderAll();
  }

  async function stopTracking(id) {
    closeMenus();
    if (!window.confirm(T.confirmStop)) return;
    let r = null;
    try {
      r = await api(`/api/items/${id}/remove`, { method: "POST" });
    } catch (e) {
      r = null;
    }
    if (!r || !r.ok) {
      window.alert(`追跡をやめられませんでした（${(r && r.body && r.body.error) || "サーバーに接続できませんでした"}）`);
      return;
    }
    removedIds.add(id);
    const idx = models.findIndex((x) => x.item.item_id === id);
    if (idx >= 0) models.splice(idx, 1);
    if (state.openId === id) dropPopup();
    if (state.lastId === id) state.lastId = null;
    renderAll();
  }

  // Acknowledges the gaps shown in this row, not ones recorded since the page was loaded.
  async function ackGaps(id, runId) {
    let r = null;
    try {
      r = await api(`/api/items/${id}/ack-gaps`, { method: "POST", body: { run_id: runId } });
    } catch (e) {
      r = null;
    }
    if (!r || !r.ok) {
      window.alert(`${T.ackFailed}（${(r && r.body && r.body.error) || "サーバーに接続できませんでした"}）`);
      return;
    }
    const idx = models.findIndex((x) => x.item.item_id === id);
    if (idx < 0) return; // removed while the request ran
    const { pending, note } = models[idx];
    models[idx] = Object.assign(buildModel(r.body.item, models[idx]), { pending, note });
    renderAll();
    reload(); // a dashboard reply already on its way may still hold the old state
  }

  // ---- header and fetch status ---------------------------------------------
  // "次の取得 …" or "まもなく取得 …" for an item's next_fetch, or null when there is none to promise: a paused item, or
  // hourly checks that have stopped or never ran. No time: the check is late, e.g. after a sleep (#31).
  function nextFetchText(next) {
    if (!next || data.job_stale || !data.job_last_run_at) return null;
    if (!next.at) return "まもなく取得（1 時間以内）";
    const sameDay = next.at.slice(0, 10) === data.generated_at.slice(0, 10);
    return `次の取得 ${sameDay ? next.at.slice(11, 16) : when(next.at)} ごろ`;
  }

  function renderTop() {
    const top = document.getElementById("top");
    const typing = document.activeElement === searchInput;
    top.textContent = "";
    const level = data.job_stale || models.some((m) => m.warn === "err") ? "err" : models.some((m) => m.warn) ? "warn" : "ok";
    const msg = data.job_stale ? `● ${T.jobStale}`
      : level === "err" ? "● 取得に失敗しているアイテムがあります"
      : level === "warn" ? `● ${T.gapWarn}`
      : data.job_last_run_at && firstActive() ? "● 全アイテム取得 OK"
      : null;
    const parts = [el("h1", {}, "RO Market Tracker"), searchBox,
      msg ? el("span", { class: `state ${level}` }, msg) : null,
      ...updateBanner(),
      data.schedule_hint ? el("span", { class: "state warn" }, `● ${data.fetch_mode === "scheduler" ? T.scheduleHintApp : T.scheduleHint}`) : null,
      data.fetch_mode === "manual" ? el("span", { class: "muted" }, T.manualOnly) : null,
      el("span", { class: "muted" }, data.job_last_run_at ? `最終確認 ${when(data.job_last_run_at)}` : T.neverFetched),
      el("button", {
        type: "button", id: "gear", class: "gear", title: T.settings, "aria-label": T.settings, "aria-expanded": String(settings.open),
        onclick: toggleSettings,
      }, gearIcon())];
    top.append(...parts.filter((p) => p != null));
    if (typing) searchInput.focus(); // re-adding the box blurred it (a reload may run while typing)
    renderStatusDetail();
  }

  // ---- updates (spec §3) ------------------------------------------------------
  // `info` is the last GET /api/update; `installError` is an install refusal, shown until the next load.
  const update = { info: null, timer: null, installError: null };

  async function loadUpdate() {
    clearTimeout(update.timer);
    update.timer = null;
    let r = null;
    try {
      r = await api("/api/update");
    } catch (e) {
      r = null;
    }
    if (!r || !r.ok) return;
    update.info = r.body;
    update.installError = null;
    redrawUpdate();
  }

  // Redraws the header and the panel, and keeps polling while the panel is open and work is going on.
  function redrawUpdate() {
    renderTop();
    renderSettings();
    clearTimeout(update.timer);
    update.timer = null;
    const st = update.info && update.info.status;
    if (settings.open && (st === "checking" || st === "downloading")) update.timer = setTimeout(loadUpdate, 2000);
  }

  function updateBanner() {
    const u = update.info;
    if (!u || !u.available) return [];
    const out = [];
    if (u.status === "ready") {
      out.push(el("span", { class: "state upd" }, `● ${T.updReady(u.latest)}`,
        el("button", { type: "button", class: "btn upd-btn", onclick: installUpdate }, T.restartUpdate)));
    } else if (u.status === "notify") {
      out.push(el("span", { class: "state upd" }, `● ${T.updNotify(u.latest)}`,
        el("button", { type: "button", class: "btn upd-btn", onclick: openReleasePage }, T.openPage)));
    }
    if (u.message && (u.status === "ready" || u.status === "notify" || u.status === "error")) {
      out.push(el("span", { class: "state warn" }, `● ${u.message}`));
    }
    if (update.installError) out.push(el("span", { class: "state err" }, `● ${update.installError}`));
    return out;
  }

  async function installUpdate() {
    let r = null;
    try {
      r = await api("/api/update/install", { method: "POST" });
    } catch (e) {
      r = null;
    }
    if (r && r.ok) return; // the app restarts
    update.installError = (r && r.body && r.body.message) || null;
    redrawUpdate();
  }

  function openReleasePage() {
    api("/api/update/open-page", { method: "POST" }).catch(() => null);
  }

  async function checkUpdate() {
    let r = null;
    try {
      r = await api("/api/update/check", { method: "POST" });
    } catch (e) {
      r = null;
    }
    if (r && r.ok) {
      update.info = r.body;
      update.installError = null;
      redrawUpdate();
    }
  }

  function updateRow() {
    const u = update.info;
    if (!u || !u.available) return [];
    let text = u.message || "";
    if (u.status === "checking") text = T.checking;
    else if (u.status === "downloading") text = T.downloading(u.percent || 0);
    else if (u.status === "ready" && !u.message) text = T.updReady(u.latest);
    else if (u.status === "notify" && !u.message) text = T.updNotify(u.latest);
    else if (u.status === "idle" && !text) text = "";
    const busy = u.status === "checking" || u.status === "downloading";
    const btn = el("button", { type: "button", class: "btn", onclick: checkUpdate }, T.checkUpdate);
    btn.disabled = busy;
    const row = el("div", { class: "srow urow" }, btn, el("span", { class: "muted" }, text));
    if (u.status === "ready") row.append(el("button", { type: "button", class: "btn", onclick: installUpdate }, T.restartUpdate));
    // A refused install shows in the panel too (spec: ⚙ とヘッダーにエラーを出す).
    if (update.installError) return [row, el("div", { class: "state err" }, `● ${update.installError}`)];
    return [row];
  }

  // ---- settings panel (Windows app) -------------------------------------------
  // `info` is the last GET /api/settings; `error`/`warnings` are shown in the panel.
  // `openFailed`: the last link did not open. `openSeq` numbers the attempts, so a late answer is dropped.
  const settings = { open: false, info: null, busy: false, error: null, openFailed: false, openSeq: 0 };

  async function toggleSettings() {
    settings.open = !settings.open;
    settings.error = null;
    settings.openFailed = false;
    settings.openSeq += 1;
    const gear = document.getElementById("gear");
    if (gear) gear.setAttribute("aria-expanded", String(settings.open)); // not renderTop: keep what is typed in the search box
    if (!settings.open) {
      clearTimeout(update.timer);
      update.timer = null;
      renderSettings();
      return;
    }
    loadUpdate();
    settings.info = null;
    renderSettings();
    let r = null;
    try {
      r = await api("/api/settings");
    } catch (e) {
      r = null;
    }
    settings.info = r && r.ok ? r.body : { available: false, version: "" };
    renderSettings();
  }

  async function changeSettings(mode, autostart) {
    settings.busy = true;
    settings.error = null;
    renderSettings();
    let r = null;
    try {
      r = await api("/api/settings", { method: "POST", body: { mode, autostart } });
    } catch (e) {
      r = null;
    }
    settings.busy = false;
    if (r && r.ok) {
      settings.info = { ...settings.info, mode, autostart, warnings: (r.body && r.body.warnings) || [] };
      // The server hides overdue/alert in manual mode, so the items change too.
      if (!(await reload())) {
        data.fetch_mode = mode;
        renderTop();
      }
    } else {
      // The selection stays at the previous values (settings.info was not touched).
      settings.error = (r && r.body && r.body.error) || `${T.switchFailed}`;
    }
    renderSettings();
  }

  async function openAbout(target) {
    const seq = ++settings.openSeq;
    settings.openFailed = false;
    renderSettings();
    let r = null;
    try {
      r = await api("/api/app/open-about", { method: "POST", body: { target } });
    } catch (e) {
      r = null;
    }
    if (seq !== settings.openSeq || (r && r.ok && r.body && r.body.ok === true)) return;
    settings.openFailed = true;
    renderSettings();
  }

  function aboutSection() {
    const link = (target, label) => el("button", { type: "button", class: "btn", onclick: () => openAbout(target) }, label);
    return el("section", { class: "about" },
      ...ABOUT_LINES.map((line) => el("div", { class: "muted" }, line)),
      el("div", { class: "srow urow" }, link("github", T.openGithub), link("rotool", T.openRotool)),
      settings.openFailed ? el("div", { class: "state err" }, `● ${T.openFailed}`) : null);
  }

  function renderSettings() {
    const box = document.getElementById("settings");
    box.textContent = "";
    box.hidden = !settings.open;
    if (!settings.open) return;
    const info = settings.info;
    if (!info) return;
    const version = el("div", { class: "muted sver" }, info.version ? `v${info.version}` : "");
    if (!info.available) {
      box.append(version);
      return;
    }
    const dis = settings.busy;
    const radios = MODE_OPTIONS.map(([key, label, desc]) => {
      const input = el("input", { type: "radio", name: "mode", value: key, onchange: () => changeSettings(key, info.autostart) });
      input.checked = info.mode === key;
      input.disabled = dis;
      return el("label", { class: "opt" }, input, el("span", {}, el("b", {}, label), el("span", { class: "muted" }, desc)));
    });
    const auto = el("input", { type: "checkbox", onchange: (e) => changeSettings(info.mode, e.target.checked) });
    auto.checked = !!info.autostart;
    auto.disabled = dis || info.mode !== "tray";
    // Three columns (spec #19): 取得 | データ | 版と更新. They stack when the window is narrow (report.css).
    const col = (title, ...children) => el("section", { class: "scol" }, el("h4", {}, title), ...children);
    box.append(
      el("div", { class: "scols" },
        col("取得", ...radios, el("label", { class: "opt" }, auto, el("span", {}, T.autostart, info.mode !== "tray" ? el("span", { class: "muted" }, "トレイ常駐のとき") : null)), el("div", { class: "muted snote" }, MODE_NOTE)),
        col("データ", el("div", {},
          el("button", { type: "button", class: "btn", onclick: () => api("/api/app/open-data-dir", { method: "POST" }).catch(() => null) }, T.openDataDir))),
        col("版と更新", version, ...updateRow())),
      ...(info.warnings || []).map((w) => el("div", { class: "state warn" }, `● ${w}`)),
    );
    if (settings.error) box.append(el("div", { class: "state err" }, `● ${settings.error}`));
    box.append(aboutSection());
  }

  // One item's fetch status: [last success, the given problems]. The fetch-status table passes the
  // open ones, the popup all of the last 7 days.
  function statusCells(m, problems) {
    const it = m.item;
    const last = it.last_success_at ? it.last_success_at.replace("T", " ") : "なし";
    const paused = it.status === "paused";
    const note = (paused ? `（${T.paused}）` : it.overdue ? "（期限を過ぎても更新なし）" : "") + (it.last_status === "error" ? "（直近は失敗）" : "");
    const lastCell = el("span", { class: it.alert ? "err" : "" }, last + note);
    const probs = el("div", { class: "probs" });
    if (!problems.length) probs.append("なし");
    for (const p of problems.slice(0, 5)) {
      probs.append(el("div", { class: p.kind === "error" ? "err" : "warn" }, `${p.at.replace("T", " ")} ${KIND_LABEL[p.kind] || p.kind}${p.detail ? "（" + p.detail + "）" : ""}`));
    }
    if (problems.length > 5) probs.append(el("div", { class: "muted" }, `ほか ${problems.length - 5} 件`));
    return [lastCell, probs];
  }

  // Only the items with a warning, and only what is still open; all OK: nothing (#18).
  function renderStatusDetail() {
    const box = document.getElementById("status-detail");
    box.textContent = "";
    const warned = models.filter((m) => m.warn);
    if (!warned.length) return;
    const det = el("details", {}, el("summary", {}, "取得の状態"));
    det.open = true;
    const table = el("table", {}, el("tr", {}, el("th", {}, "アイテム"), el("th", {}, "最終成功"), el("th", {}, "問題"), el("th", {}, "")));
    for (const m of warned) {
      const gaps = openGaps(m.item);
      // Gaps first: the list is cut at 5, and the button must not acknowledge a gap it does not show.
      const [lastCell, probs] = statusCells(m, [...gaps, ...openFailures(m.item)]);
      const paused = m.item.status === "paused";
      if (paused && !m.item.alert) lastCell.className = "muted";
      const ack = gaps.length ? el("button", {
        type: "button", class: "ack", "aria-label": `${m.item.name}: ${T.ackGaps}`,
        onclick: () => ackGaps(m.item.item_id, Math.max(...gaps.map((p) => p.id))),
      }, T.ackGaps) : null;
      table.append(el("tr", {}, el("td", {}, m.item.name), el("td", {}, lastCell), el("td", {}, probs), el("td", {}, ack)));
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

  function closeMenus() {
    document.querySelectorAll(".menupop").forEach((p) => p.remove());
  }
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".menupop, .menu")) closeMenus();
    if (!searchBox.contains(e.target)) hideDrop();
  });

  function toggleMenu(tile, id) {
    const open = tile.querySelector(".menupop");
    closeMenus();
    if (open) return;
    const stop = el("button", { type: "button", onclick: (e) => { e.stopPropagation(); stopTracking(id); } }, "追跡をやめる");
    const row = tile.closest("tr");
    // In the row table the last rows open the menu upward, so a scrolling table does not cut it off.
    const up = row && !row.nextElementSibling?.nextElementSibling;
    tile.append(el("div", { class: "menupop" + (up ? " up" : ""), role: "menu", onclick: (e) => e.stopPropagation() }, stop));
    stop.focus();
  }

  function clickTile(id) {
    openPopup(id, { send: true });
  }

  // ---- the item list: tiles or rows (#18) -----------------------------------
  const LIST_KEY = { view: "rotracker.listView", sort: "rotracker.listSort" };
  const VIEW_OPTIONS = [["tile", "タイル"], ["row", "一覧"]];
  const SORT_OPTIONS = [["added", "追加順"], ["name", "名前順"], ["moved", "よく動いた順"]];
  function storedChoice(key, options) {
    try {
      const v = localStorage.getItem(LIST_KEY[key]);
      if (options.some(([k]) => k === v)) return v;
    } catch (e) {
      // no storage: the default
    }
    return options[0][0];
  }
  // pausedOpen: the folded paused items are shown. onlyPaused: what the last draw saw, so the
  // group opens by itself only when the list becomes "paused items only", not on every reload.
  const listState = { view: storedChoice("view", VIEW_OPTIONS), sort: storedChoice("sort", SORT_OPTIONS), pausedOpen: false, onlyPaused: null };
  function setListChoice(key, value) {
    listState[key] = value;
    try {
      localStorage.setItem(LIST_KEY[key], value);
    } catch (e) {
      // kept for this page only
    }
    renderTiles();
  }

  const isPaused = (m) => m.item.status === "paused";
  function summaryOf(m) {
    const sel = selectedTrades(m);
    return { sel, s: ROAgg.summarize(sel, data.generated_at, m.historyStart) };
  }
  // Item ids not paused, in the list's order; prev/next walk the same order.
  function activeOrder() {
    const entries = models.filter((m) => !isPaused(m)).map((m) => {
      const ch = summaryOf(m).s.line7.change;
      return { id: m.item.item_id, name: m.item.name, order: models.indexOf(m), change: ch ? ch.pct : null };
    });
    return ROAgg.sortItems(entries, listState.sort);
  }

  function segButtons(options, current, onPick, label) {
    const seg = el("div", { class: "seg", role: "group", "aria-label": label });
    for (const [key, text] of options) {
      seg.append(el("button", {
        type: "button", class: key === current ? "on" : "", "aria-pressed": String(key === current),
        onclick: () => onPick(key),
      }, text));
    }
    return seg;
  }

  function openOnKeys(node, id) {
    node.addEventListener("keydown", (e) => {
      if (e.target === node && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault();
        clickTile(id);
      }
    });
  }
  function menuButton(host, id) {
    return el("button", {
      type: "button", class: "menu", title: "メニュー", "aria-label": "メニュー", "aria-haspopup": "menu",
      onclick: (e) => { e.stopPropagation(); toggleMenu(host, id); },
    }, "⋯");
  }
  const warnMark = (m) => (m.warn ? el("span", { class: `mark ${m.warn}`, title: "取得の状態を確認" }, "⚠ ") : null);

  function renderTiles() {
    const box = document.getElementById("tiles");
    box.textContent = "";
    if (!data || !models.length) return; // the notice says what to do
    const active = activeOrder().map(findModel);
    const paused = models.filter(isPaused);
    const onlyPaused = !active.length;
    if (onlyPaused && listState.onlyPaused !== true) listState.pausedOpen = true;
    listState.onlyPaused = onlyPaused;

    box.append(el("div", { class: "listbar" },
      el("span", { class: "lb" }, "並べ替え"),
      segButtons(SORT_OPTIONS, listState.sort, (k) => setListChoice("sort", k), "並べ替え"),
      el("span", { class: "vseg" }, segButtons(VIEW_OPTIONS, listState.view, (k) => setListChoice("view", k), "並べ方"))));

    const fold = paused.length
      ? el("button", {
        type: "button", class: "fold", "aria-expanded": String(listState.pausedOpen),
        onclick: () => { listState.pausedOpen = !listState.pausedOpen; renderTiles(); },
      }, `${listState.pausedOpen ? "▼" : "▶"} 停止中のアイテム（${paused.length}）`,
        listState.pausedOpen ? null : el("span", { class: "foldnames" }, `　${paused.map((m) => m.item.name).join("・")}`))
      : null;
    const dates = lastDays(SPARK_DAYS); // fixed: the period switch belongs to the detail chart only

    if (listState.view === "row") {
      const table = el("table", { class: "list" }, el("tr", {},
        ...["名前", "直近の価格", "直近", "7日線", "28日線", "推移", "位置", ""].map((h, i) => el("th", { class: i === 1 ? "num" : "" }, h))));
      for (const m of active) table.append(itemRow(m, dates));
      if (fold) table.append(el("tr", { class: "foldrow" }, el("td", { colspan: "8" }, fold)));
      if (listState.pausedOpen) for (const m of paused) table.append(itemRow(m, dates));
      box.append(el("div", { class: "tablewrap" }, table));
    } else {
      if (active.length) box.append(el("div", { class: "grid" }, ...active.map((m) => itemTile(m, dates))));
      if (fold) box.append(fold);
      if (fold && listState.pausedOpen) box.append(el("div", { class: "grid" }, ...paused.map((m) => itemTile(m, dates))));
    }
  }

  function itemTile(m, dates) {
    const it = m.item;
    const paused = isPaused(m);
    const tile = el("div", {
      class: "tile" + (it.item_id === state.lastId ? " sel" : "") + (paused ? " paused" : ""),
      role: "button", tabindex: "0", "data-item": String(it.item_id),
      onclick: () => clickTile(it.item_id),
    });
    openOnKeys(tile, it.item_id);
    tile.append(menuButton(tile, it.item_id));
    tile.append(el("div", { class: "tname" }, warnMark(m), it.name));
    if (m.combos.length > 1) tile.append(el("div", { class: "tcombo" }, ROAgg.selectionLabel(m.filters)));
    const { sel, s } = summaryOf(m);
    if (!s.latest) {
      tile.append(el("div", { class: "tempty" }, "データなし"));
    } else {
      tile.append(
        el("div", { class: "tprice" }, N(s.latest.price)),
        el("div", { class: "tsub" }, `直近 ${when(s.latest.log_date)}${s.latest.adjusted ? "（カード除外）" : ""}`),
        el("div", { class: "tlines" }, ...tileLine(7, s.line7), ...tileLine(28, s.line28)),
        sparkline(ROAgg.rollingMedian(sel, 7, dates, m.historyStart).map((p) => p.value))
      );
    }
    if (paused) {
      tile.append(el("div", { class: "pausedtag" }, `停止中（${it.paused_at ? monthDay(it.paused_at) : "?"} から）・開くと再開`));
    } else if (s.band && s.band.position) {
      const [label, cls] = POSITION[s.band.position];
      tile.append(el("span", { class: `badge ${cls}` }, label));
    }
    return tile;
  }

  // 7日線 / 28日線 in a row: the arrow and the change; "—" when the line or its change is unknown.
  function rowLine(l) {
    if (l.value == null || !l.change) return el("span", { class: "muted" }, "—");
    return el("span", { class: arrowClass(l.change.arrow) }, `${l.change.arrow} ${pct(l.change.pct)}`);
  }

  function itemRow(m, dates) {
    const it = m.item;
    const paused = isPaused(m);
    const { sel, s } = summaryOf(m);
    const tr = el("tr", {
      class: "row" + (it.item_id === state.lastId ? " sel" : "") + (paused ? " paused" : ""),
      role: "button", tabindex: "0", "data-item": String(it.item_id),
      onclick: () => clickTile(it.item_id),
    });
    openOnKeys(tr, it.item_id);
    const mcell = el("td", { class: "mcell" });
    mcell.append(menuButton(mcell, it.item_id));
    const position = paused ? el("span", { class: "badge mid" }, T.paused)
      : s.band && s.band.position ? el("span", { class: `badge ${POSITION[s.band.position][1]}` }, POSITION[s.band.position][0])
      : null;
    tr.append(
      el("td", { class: "name" }, warnMark(m), it.name, m.combos.length > 1 ? el("span", { class: "tcombo" }, ROAgg.selectionLabel(m.filters)) : null),
      el("td", { class: "num" }, s.latest ? N(s.latest.price) : el("span", { class: "muted" }, "—")),
      el("td", { class: "when" }, s.latest ? when(s.latest.log_date) : ""),
      el("td", {}, rowLine(s.line7)),
      el("td", {}, rowLine(s.line28)),
      el("td", {}, sparkline(ROAgg.rollingMedian(sel, 7, dates, m.historyStart).map((p) => p.value))),
      el("td", {}, position),
      mcell);
    return tr;
  }

  // Prev/next in the popup: only look (no /open, spec「HUMAN の判断」), skipping paused items.
  function stepPopup(delta) {
    const id = ROAgg.stepItem(activeOrder(), state.openId, delta);
    if (id != null && id !== state.openId) openPopup(id, { send: false });
  }

  // ---- detail panel -----------------------------------------------------------
  let charts = [];

  function setHash(id) {
    try {
      history.replaceState(null, "", id == null ? location.pathname + location.search : `#item-${id}`);
    } catch (e) {
      // Losing the hash only loses the selection on reload.
    }
  }

  // send: POST /open for it (a click in the list or search). Prev/next and the URL hash only look.
  function openPopup(id, opts) {
    const fresh = state.openId == null;
    if (fresh) state.openerId = id;
    state.openId = id;
    state.lastId = id;
    state.notice = null;
    setHash(id);
    if (fresh) setInert(true);
    renderAll();
    if (fresh) document.getElementById("detail").focus({ preventScroll: true });
    if (opts && opts.send) openItem(id);
  }

  function popupNav(m) {
    const others = activeOrder().filter((id) => id !== m.item.item_id).length;
    const step = (delta, text) => {
      const b = el("button", { type: "button", "data-focus": delta < 0 ? "prev" : "next", onclick: () => stepPopup(delta) }, text);
      b.disabled = !others;
      return b;
    };
    return el("div", { class: "pnav" }, step(-1, "‹ 前"), step(1, "次 ›"),
      el("button", { type: "button", class: "pclose", "data-focus": "close", title: "閉じる", "aria-label": "閉じる", onclick: () => closePopup() }, "×"));
  }

  // Closes the popup without drawing (the caller draws).
  function dropPopup() {
    if (state.openId == null) return;
    state.openId = null;
    setHash(null);
    setInert(false);
  }

  function closePopup() {
    if (state.openId == null) return;
    dropPopup();
    renderAll();
    const opener = document.querySelector(`[data-item="${state.openerId}"]`);
    if (opener) opener.focus();
  }

  // While the popup is open nothing behind it takes focus or scrolls.
  function setInert(on) {
    for (const id of ["top", "settings", "status-detail", "notice", "tiles"]) document.getElementById(id).inert = on;
    document.documentElement.style.overflow = on ? "hidden" : "";
  }

  document.querySelector("#pop .pop-back").addEventListener("click", () => closePopup());
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.openId != null) {
      e.preventDefault();
      closePopup();
    }
  });

  function chips(m) {
    const box = el("div", { class: "chips" });
    for (const g of m.groups) {
      const row = el("span", { class: "chipgroup" }, el("span", { class: "muted" }, g.label));
      for (const v of g.values) {
        const on = m.filters[g.key] && m.filters[g.key].has(v);
        row.append(el("button", {
          type: "button", class: "chip" + (on ? " on" : ""), "data-focus": `chip-${g.key}-${v}`,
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
    const det = el("details", { class: "combos" }, el("summary", { "data-focus": "combos" }, `よく取引される組み合わせ（${m.combos.length} 行・全期間、カードの有無はまとめる）`));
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

  function viewSwitch() {
    const seg = el("div", { class: "seg", role: "group", "aria-label": "チャートの期間" });
    for (const [key, v] of Object.entries(VIEWS)) {
      seg.append(el("button", {
        type: "button", class: key === state.view ? "on" : "", "aria-pressed": String(key === state.view), "data-focus": `view-${key}`,
        title: `直近 ${v.days} 日・${v.lines[0]} 日線と ${v.lines[1]} 日線`,
        onclick: () => { state.view = key; renderDetail(); },
      }, v.label));
    }
    return seg;
  }

  function renderDetail() {
    const pop = document.getElementById("pop");
    const box = document.getElementById("detail");
    const m = state.openId == null ? null : findModel(state.openId);
    // Same item redrawn (a reload, a chip): keep the scroll and the focus. Another item: from the top.
    const same = m && box.dataset.item === String(m.item.item_id);
    const scroll = same ? box.scrollTop : 0;
    const hadFocus = box.contains(document.activeElement);
    // A redraw replaces every control: remember which one had focus and focus its new copy (#18 review).
    const focusKey = hadFocus && document.activeElement.closest("[data-focus]") ? document.activeElement.closest("[data-focus]").dataset.focus : null;
    charts.forEach((c) => c.destroy());
    charts = [];
    box.textContent = "";
    if (!m && state.openId != null) {
      // Opened from search before this page has the item: wait for /open's reply.
      pop.hidden = false;
      delete box.dataset.item;
      box.setAttribute("aria-label", T.updating);
      box.append(el("div", { class: "dhead" }, el("h2", {}, el("span", { class: "upd" }, T.updating)),
        el("div", { class: "pnav" }, el("button", { type: "button", class: "pclose", "data-focus": "close", title: "閉じる", "aria-label": "閉じる", onclick: () => closePopup() }, "×"))));
      return;
    }
    if (!m) {
      pop.hidden = true;
      delete box.dataset.item;
      box.removeAttribute("aria-label");
      return;
    }
    pop.hidden = false;
    box.dataset.item = String(m.item.item_id);
    box.setAttribute("aria-label", m.item.name); // the dialog's name: not the h2, which also has the ID and status
    const sel = selectedTrades(m);
    const s = ROAgg.summarize(sel, data.generated_at, m.historyStart);
    const status = m.pending ? el("span", { class: "upd" }, T.updating)
      : m.note ? el("span", { class: `upd ${m.note.cls}` }, m.note.text)
      : m.item.status === "paused" ? el("span", { class: "upd muted" }, T.pausedDetail)
      : null;
    box.append(el("div", { class: "dhead" },
      el("h2", {}, `${m.item.name}`, el("span", { class: "muted small" }, `（ID ${m.item.item_id}）`), status),
      m.item.status !== "paused" && s.band && s.band.position
        ? el("span", { class: `badge ${POSITION[s.band.position][1]}` }, POSITION[s.band.position][0]) : null,
      s.short ? el("span", { class: "muted dshort" }, `3 日線は 7 日線より ${pct(s.short.pct)}`) : null,
      popupNav(m)));
    if (m.groups.length) box.append(chips(m));
    const band = s.band ? `${N(s.band.q1)}〜${N(s.band.q3)}` : el("span", { class: "muted small" }, "データなし");
    box.append(el("div", { class: "stats" },
      statCard("直近", s.latest ? N(s.latest.price) : el("span", { class: "muted small" }, "データなし"),
        s.latest ? el("span", { class: "small muted" }, ` ${when(s.latest.log_date)}${s.latest.adjusted ? " カード除外" : ""}`) : null),
      lineStat(7, s.line7), lineStat(28, s.line28), statCard("普段の帯（7 日の 25〜75%）", band)));

    const v = VIEWS[state.view];
    box.append(el("div", { class: "chart-head" }, viewSwitch()));
    const shown = ROAgg.filterTrades(sel, { days: v.days }, data.generated_at);
    if (!shown.length) {
      box.append(el("div", { class: "empty" }, "データなし"));
    } else if (typeof Chart === "undefined") {
      box.append(el("p", { class: "err" }, "Chart.js を読み込めませんでした（インターネット接続を確認してください）。"));
    } else {
      const mainBox = el("div", { class: "chart-main" }, el("canvas"));
      const countBox = el("div", { class: "chart-count" }, el("canvas"));
      box.append(mainBox, el("div", { class: "small muted ctitle" }, "取引件数（日ごと）"), countBox);
      drawCharts(m, sel, shown, mainBox, countBox);
    }
    const combos = comboTable(m);
    if (combos) box.append(combos);
    const [last, probs] = statusCells(m, m.item.problems);
    const next = nextFetchText(m.item.next_fetch);
    box.append(el("div", { class: "istatus small muted" },
      el("div", {}, `最終成功 `, last, `${next ? `　${next}` : ""}　直近 7 日の問題 ${m.item.problems.length ? `${m.item.problems.length} 件` : "なし"}`),
      m.item.problems.length ? probs : null));
    box.scrollTop = scroll;
    if (hadFocus && !box.contains(document.activeElement)) {
      const again = focusKey ? [...box.querySelectorAll("[data-focus]")].find((n) => n.dataset.focus === focusKey && !n.disabled) : null;
      (again || box).focus({ preventScroll: true });
    }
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
    // Both charts share this x axis and a fixed y-axis width, so a day's points and its bar line up
    // (#18): the same range, the same ticks at noon every tickDays days, the same labels.
    const DAY = 86400000;
    const dayAxis = (gridOn) => ({
      type: "linear", offset: false, min: noon(dates[0]) - DAY / 2, max: noon(end) + DAY / 2,
      afterBuildTicks: (scale) => {
        const ticks = [];
        const step = VIEWS[state.view].tickDays * DAY;
        for (let v = noon(dates[0]); v <= noon(end); v += step) ticks.push({ value: v });
        scale.ticks = ticks;
      },
      ticks: { color: fg, font: tickFont, autoSkip: false, maxRotation: 0, callback: (ms) => { const d = new Date(ms); return `${d.getMonth() + 1}/${d.getDate()}`; } },
      grid: gridOn ? { color: grid } : { display: false },
    });
    const yAxisWidth = (scale) => { scale.width = 64; };
    // No automatic padding: Chart.js pads the price chart for its point markers and not the bar
    // chart, which would shift one plot against the other.
    const LAYOUT = { autoPadding: false, padding: { top: 8, right: 12, bottom: 0, left: 0 } };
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
        layout: LAYOUT,
        interaction: { mode: "nearest", intersect: false },
        scales: {
          x: dayAxis(true),
          y: {
            min: axis.min, max: axis.max, afterFit: yAxisWidth,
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
      data: { datasets: [{ label: "取引件数", data: [...perDay].map(([d, n]) => ({ x: noon(d), y: n })), backgroundColor: "rgba(120,120,120,0.5)" }] },
      options: {
        animation: false, maintainAspectRatio: false, layout: LAYOUT, plugins: { legend: { display: false } },
        scales: {
          x: dayAxis(false),
          y: { beginAtZero: true, afterFit: yAxisWidth, ticks: { precision: 0, color: fg, font: tickFont }, grid: { color: grid } },
        },
      },
    }));
  }

  // ---- start ------------------------------------------------------------------
  // After the first successful load: #item-<ID> of an item being tracked opens its popup, without
  // counting as opened (no /open, spec §2). Nothing opens by itself otherwise.
  let hashRestored = false;
  function restoreFromHash() {
    hashRestored = true;
    const fromHash = /^#item-(\d+)$/.exec(location.hash);
    const m = fromHash ? findModel(Number(fromHash[1])) : null;
    if (m && m.item.status === "active") openPopup(m.item.item_id, { send: false });
    else setHash(null);
  }

  // Reads /api/dashboard again and redraws, keeping the selection and each item's filters.
  // Returns false (and changes nothing) when the server cannot be read.
  async function reloadOnce() {
    let r = null;
    try {
      r = await api("/api/dashboard");
    } catch (e) {
      r = null;
    }
    if (!r || !r.ok) return false;
    data = r.body;
    const fresh = data.items.filter((i) => !removedIds.has(i.item_id)).map((item) => {
      const prev = findModel(item.item_id);
      return prev && prev.pending ? prev : buildModel(item, prev); // its own reply will replace it
    });
    // An item being added may not be on the server yet: keep its tile until its reply comes.
    for (const m of models) {
      if (m.pending && !removedIds.has(m.item.item_id) && !fresh.includes(m)) fresh.push(m);
    }
    const openBefore = state.openId != null ? findModel(state.openId) : null;
    models = fresh;
    state.loadError = false;
    if (state.openId != null && !findModel(state.openId)) {
      dropPopup();
      // Removed elsewhere; an add that never reached the server was not removed, it failed.
      if (openBefore && !openBefore.placeholder) state.notice = T.removed;
    }
    if (state.lastId != null && !findModel(state.lastId)) state.lastId = null;
    renderAll();
    if (!hashRestored) restoreFromHash();
    loadUpdate();
    return true;
  }

  // One reload at a time; a call during one runs another after it, so its caller sees fresh data.
  let reloadRun = null;
  let reloadAgain = false;
  function reload() {
    if (reloadRun) {
      reloadAgain = true;
      return reloadRun;
    }
    reloadRun = (async () => {
      let ok = false;
      do {
        reloadAgain = false;
        ok = await reloadOnce();
      } while (reloadAgain);
      return ok;
    })().finally(() => { reloadRun = null; });
    return reloadRun;
  }

  const RELOAD_EVERY_MS = 5 * 60 * 1000;
  const visible = () => document.visibilityState === "visible";

  async function start() {
    if (!(await reload())) {
      state.loadError = true;
      renderNotice();
    }
  }
  // The app window lives for days and is often only hidden: read the data again whenever it is
  // looked at, and every few minutes while it is visible. A failed first load recovers the same way.
  window.addEventListener("focus", () => reload());
  document.addEventListener("visibilitychange", () => { if (visible()) reload(); });
  setInterval(() => { if (visible()) reload(); }, RELOAD_EVERY_MS);
  window.roReload = () => { reload(); }; // called by the app after it shows the window
  start();
})();
