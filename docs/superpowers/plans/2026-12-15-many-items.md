# アイテムが多いときの画面（#18）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 詳細をポップアップにし、一覧をタイルと行で切り替えられるようにして、20 個のアイテムでも煩雑にならない画面にする。

**Architecture:** 画面は `rotracker/report_assets/` の素の JS（`report.js`）と CSS だけで描いている。並べ替えと前後の移動の計算は純粋関数として `aggregate.js`（`ROAgg`）に置き、`node --test` で確かめる。描画と状態は `report.js` で直し、確かめは `tests/browser/serve_fixture.py` と playwright-cli で撮った画面で行う。サーバーと API は変えない。

**Tech Stack:** 素の JavaScript、Chart.js（同梱の `chart.umd.min.js`）、Python の fixture サーバー、`node --test`、playwright-cli

**Spec:** `docs/superpowers/specs/2026-12-15-many-items-design.md`

## Global Constraints

- 直すのは `rotracker/report_assets/`（`report.js`、`report.css`、`index.html`、`aggregate.js`）、`tests/js/aggregate.test.mjs`、`tests/browser/serve_fixture.py`、`README.md` の画像。サーバー（`/api/...`）とデータは変えない。
- 画面の言葉は日本語。今ある言葉はそのまま使う（「追跡をやめる」「更新中…」「このアイテムは外されています。検索から追加してください」「検索から追加してください」など）。
- 新しい言葉は spec のとおり:
  - 「並べ替え」「追加順」「名前順」「よく動いた順」
  - 「タイル」「一覧」
  - 「‹ 前」「次 ›」「×」
  - 「▶ 停止中のアイテム（N）」
  - 「検索から追加するか、停止中のアイテムを押して再開してください」
  - 「取引件数（日ごと）」
- タイルの最小の幅は 220px。
- 窓が 800px 以下のときは、一覧（行）の表を横にスクロールし、ポップアップの余白を小さくする。
- `/open` を送るのは、一覧のアイテムを押したときと検索から開いたときだけ。「‹ 前」「次 ›」と URL の `#item-<ID>` では送らない。
- `localStorage` のキーは `rotracker.listView`（`"tile"` か `"row"`）と `rotracker.listSort`（`"added"`、`"name"`、`"moved"`）。既定は `"tile"` と `"added"`。
- テストのコマンドは `node --test tests/js/*.mjs` と `python3 -m unittest discover -s tests`。両方が通ること。

## Review Focus

1. **データの読み直し**（窓を前に出したとき、5 分ごと）**の間もポップアップが保たれる。** 開いたまま、絞り込み・期間・中のスクロール位置が変わらず、勝手に開いたり別のアイテムに変わったりしない。読み直しで `renderAll()` が走るたびに、ポップアップの DOM を作り直してスクロールが先頭に戻るのが一番起きやすい。Task 2 の確かめで、スクロールしてから `window.roReload()` を呼んで撮る。
2. **開いていたアイテムが読み直しで消えた。** ポップアップが閉じ、一覧の上に「このアイテムは外されています。検索から追加してください」が出る。「追跡をやめる」で自分で外したときは出ない。Task 2 で、fixture の DB から行を消して確かめる。
3. **停止中しかない（`--all-paused`）。** 停止中のまとまりが最初から開き、文が出る。停止中のアイテムを押すと `/open` で再開し、ポップアップに「更新中…」が出る。Task 3 で撮る。
4. **前・次が停止中を飛ばし、`/open` を送らない。** 並べ替えを変えたら、前・次もその順に従う。Task 1 のテストと、Task 3 でサーバーのログに `/open` が出ないことで確かめる。
5. **2 つのグラフで同じ日が縦に並ぶ**（短期・中長期、狭い窓）。取引件数の棒が縦軸の数字にかぶらない。Task 4 で撮って、上下の目盛りの x 座標を `chart.scales.x.getPixelForValue` で比べる。

---

### Task 1: 並べ替えと前後の移動の計算

**Files:**
- Modify: `rotracker/report_assets/aggregate.js`（関数を足し、`api` に載せる）
- Test: `tests/js/aggregate.test.mjs`

**Interfaces:**
- Produces:
  - `ROAgg.sortItems(entries, mode) -> number[]`
    - `entries` は `{ id: number, name: string, order: number, change: number | null }` の配列。`order` は追加順の番号、`change` は 7 日線の 7 日前からの変化の %（わからなければ null）。
    - `mode` は `"added" | "name" | "moved"`。知らない値は `"added"` として扱う。
    - 返すのは並べた `id` の配列。
  - `ROAgg.stepItem(ids, currentId, delta) -> number | null`
    - `ids` の中で `currentId` から `delta`（+1 か −1）だけ動いた id を返す。端では反対の端に回る。
    - `currentId` が `ids` にないときは、+1 なら先頭、−1 なら末尾を返す。
    - `ids` が空なら null を返す。

- [ ] **Step 1: 失敗するテストを書く**（`tests/js/aggregate.test.mjs` の import に `sortItems, stepItem` を足す）

```js
const E = (id, name, order, change) => ({ id, name, order, change });
const items = [E(1, "時間の宝石", 0, 2), E(2, "エンペリウム", 1, -9), E(3, "オリデオコン", 2, null), E(4, "イグドラシルの実", 3, 9)];

test("sortItems added keeps the order", () => {
  assert.deepEqual(sortItems(items, "added"), [1, 2, 3, 4]);
});
test("sortItems name uses Japanese order", () => {
  assert.deepEqual(sortItems(items, "name"), [4, 2, 3, 1]);
});
test("sortItems moved: biggest absolute change first, unknown last, ties by order", () => {
  assert.deepEqual(sortItems(items, "moved"), [2, 4, 1, 3]);
  assert.deepEqual(sortItems([E(1, "a", 0, -5), E(2, "b", 1, 5)], "moved"), [1, 2]);
});
test("sortItems unknown mode is added", () => {
  assert.deepEqual(sortItems(items, "zzz"), [1, 2, 3, 4]);
});
test("stepItem wraps around and starts from an end", () => {
  assert.equal(stepItem([5, 6, 7], 7, 1), 5);
  assert.equal(stepItem([5, 6, 7], 5, -1), 7);
  assert.equal(stepItem([5, 6, 7], 6, 1), 7);
  assert.equal(stepItem([5, 6, 7], 99, 1), 5);
  assert.equal(stepItem([5, 6, 7], 99, -1), 7);
  assert.equal(stepItem([], 1, 1), null);
});
```

- [ ] **Step 2: 失敗を確かめる**

Run: `node --test tests/js/aggregate.test.mjs`
Expected: FAIL（`sortItems is not a function`）

- [ ] **Step 3: `sortItems` と `stepItem` を `aggregate.js` に書き、`api` に足す**

名前順は `a.name.localeCompare(b.name, "ja")`。並べ替えは元の配列を変えないこと。

- [ ] **Step 4: 通ることを確かめる**

Run: `node --test tests/js/*.mjs`
Expected: PASS（今あるテストも全部）

- [ ] **Step 5: Commit**

```bash
git add rotracker/report_assets/aggregate.js tests/js/aggregate.test.mjs
git commit -m "aggregate: sortItems and stepItem for the item list (#18)"
```

---

### Task 2: 詳細をポップアップにし、状態を分ける

**Files:**
- Modify: `rotracker/report_assets/index.html`
- Modify: `rotracker/report_assets/report.js`
  - `state`
  - `select`
  - `clickTile`
  - `addItem`
  - `applyItemResponse`
  - `stopTracking`
  - `autoSelect`
  - `reloadOnce`
  - `renderDetail`
  - `setHash`
- Modify: `rotracker/report_assets/report.css`（`/* detail */` の節）
- Modify: `tests/browser/serve_fixture.py`（`--many`）

**Interfaces:**
- Consumes: なし（Task 1 は Task 3 で使う）
- Produces（Task 3・4 が使う）:
  - `state.openId: number | null`: ポップアップで開いているアイテム。null なら閉じている。
  - `state.lastId: number | null`: 最後に開いたアイテム。タイルや行の `sel` の印に使う。
  - `openPopup(id: number, { send: boolean })`: ポップアップを開く。
    - `state.openId` と `state.lastId` を `id` にし、ハッシュを付ける。
    - `send` が true なら `openItem(id)`（`/open`）を呼ぶ。
  - `closePopup()`: ポップアップを閉じる。
    - `state.openId = null` にし、ハッシュを外す。
    - フォーカスを、押したタイルか行（`[data-item="<id>"]`）に戻す。
  - DOM: `index.html` に `<div id="pop" hidden><div class="pop-back"></div><section id="detail" role="dialog" aria-modal="true" tabindex="-1"></section></div>`。`#detail` は今の場所（`#tiles` の下）から移す。

- [ ] **Step 1: fixture に `--many` を足す**
  - `serve_fixture.py` に `--many` を足す。付けると、`SEEDS` のあとに 17 個のアイテムを足す。
    - `item_id` は `900001`〜`900017`、名前は `ダミー01`〜`ダミー17`。
    - 取引は `FixtureGet(overrides={id: bytes})` で渡す。中身は `item_25865.json` の各行の `price` を、アイテムごとに `(1 + k * 0.37)` 倍したもの（k は 1〜17）。
  - `seed()` に `many` 引数を足し、`attempt_item` で取得してから足す。`--all-paused` のときは足したものも停止中にする。

Run: `python3 tests/browser/serve_fixture.py --port 8796 --many` を背景で起動し、`curl -s localhost:8796/api/dashboard | python3 -c "import json,sys; print(len(json.load(sys.stdin)['items']))"`
Expected: `20`

- [ ] **Step 2: 状態を分ける**
  - `state` の `selected` をなくし、`openId` と `lastId` に置き換える。
  - `autoSelect()` を `restoreFromHash()` に置き換える。
    - `#item-<ID>` があり、そのアイテムが追跡中のときだけ `openPopup(id, { send: false })` を呼ぶ。
    - 起動時の最初の読み込みで 1 回だけ呼ぶ。`reloadOnce` からは呼ばない。
  - `select(id)` は `openPopup(id, { send: false })` に、`clickTile(id)` は `openPopup(id, { send: true })` に置き換える。
  - 検索の候補から開く・追加する流れ（`pickCandidate` → `openItem` / `addItem`）では、`addItem` の中の `select(id)` を `openPopup(id, { send: false })` にする（追加の POST がすでに出ている）。追跡中か停止中のアイテムを候補から開くとき（今の `select(id); openItem(id)`）は `openPopup(id, { send: true })` にする。

- [ ] **Step 3: ポップアップの見た目と閉じ方**
  - `#pop` は `position: fixed; inset: 0; z-index: 20`。
  - `.pop-back` は暗い幕（`rgba(15,20,30,.45)`）。
  - `#detail` は `position: absolute; inset: 24px max(24px, calc((100% - 1240px) / 2)); overflow: auto`。窓が 800px 以下なら inset を 8px にする。
  - 詳細の見出しの右に「‹ 前」「次 ›」「×」のボタンを置く。前・次は Task 3 で動かす。ここでは「×」だけ動かす。
  - 閉じ方は 3 つ。
    - 「×」を押す
    - `.pop-back` を押す
    - `keydown` の `Escape`（ポップアップが開いているときだけ）
  - どれでも `closePopup()` を呼ぶ。
  - 開いたら `#detail` にフォーカスを移す。
  - 開いている間は、`#top`、`#settings`、`#status-detail`、`#tiles` に `inert` を付ける。閉じたら外す。

- [ ] **Step 4: 描き直しで中身とスクロールを保つ**
  - `renderDetail()` は、ポップアップが開いていれば `#detail.scrollTop` を覚えておき、描き直したあとに戻す。
  - `state.openId` が null なら `#pop` を `hidden` にして何も描かない。
  - `state.combosOpen` は今のまま使う。

- [ ] **Step 5: 外されたときの動き**
  - `stopTracking` は、外したのが `state.openId` なら `closePopup()` する。知らせは出さない。`lastId` が同じなら null にする。
  - `applyItemResponse` が 409 か `removed` を受けたときは、`state.openId` がその id なら `closePopup()` して、`state.notice = T.removed` にする。
  - `reloadOnce` は、新しいデータに `state.openId` がないとき、同じく閉じて `state.notice = T.removed` にする。
  - `state.notice` は一覧の上（`#tiles` の前の新しい `<p id="notice">`）に出す。消えるのは、次にポップアップを開いたとき。

- [ ] **Step 6: 確かめる**
  - fixture（`--many`）を開き、次のことを playwright-cli で確かめる。
    - タイルを押すとポップアップが開く。
    - 「×」、幕、Esc の 3 つで閉じる。
    - 閉じたあと、一覧のスクロール位置が変わらない。
  - ポップアップの中をスクロールしてから `window.roReload()` を呼ぶ。開いたままで、スクロール位置も変わらないこと（Review Focus 1）。
  - 開いているアイテムを fixture の DB から消し（`UPDATE items SET status='removed' WHERE item_id=…`）、`window.roReload()` を呼ぶ。ポップアップが閉じて知らせが出ること（Review Focus 2）。
  - 再読み込みしても、ハッシュがなければ何も開かないこと。

Expected: どれも書いたとおりに動く。console に error がない。

Run: `node --test tests/js/*.mjs && python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add rotracker/report_assets tests/browser/serve_fixture.py
git commit -m "Detail opens as a popup; open and last-opened items are separate (#18)"
```

---

### Task 3: 一覧の切り替え・並べ替え・停止中・前後

**Files:**
- Modify: `rotracker/report_assets/report.js`
  - `renderTiles` を `renderList` にし、その中でタイルと行に分ける
  - 帯の描画を足す
  - 前後のボタン
- Modify: `rotracker/report_assets/report.css`（`/* tiles */` の節と、行の表の節を新しく）

**Interfaces:**
- Consumes:
  - `ROAgg.sortItems`、`ROAgg.stepItem`（Task 1）
  - `state.openId`、`state.lastId`、`openPopup`、`closePopup`（Task 2）
- Produces: `listState = { view: "tile" | "row", sort: "added" | "name" | "moved", pausedOpen: boolean }`。読み込み時に `localStorage` から復元する。`pausedOpen` は覚えない。

- [ ] **Step 1: 帯と並べ替え**
  - `#tiles` の上に帯を描く。
    - 左: 「並べ替え」と、ボタン 3 つ（`.seg`、押されたものに `on`）
    - 右: 「タイル｜一覧」
  - 押したら `listState` を変え、`localStorage` に保ち、一覧を描き直す。
  - 追跡中のアイテムの並びは `ROAgg.sortItems` で決める。渡すものは次のとおり。
    - `order`: `models` の中の位置
    - `change`: `summarize(selectedTrades(m), …).line7.change?.pct ?? null`
  - 停止中は追加順のまま、後ろにまとめる。

- [ ] **Step 2: タイル**
  - 今のタイルを使う。`#tiles` のグリッドの最小の幅を 260px から 220px にする。
  - `sel` の印は `state.lastId` で付ける。
  - 停止中のタイルは、畳んだ行「▶ 停止中のアイテム（N）　名前・名前…」の後ろに、`listState.pausedOpen` のときだけ並べる。
  - 畳んだ行は `button` で作り、押すと開閉する。開いているときは「▼ 停止中のアイテム（N）」と出す。

- [ ] **Step 3: 一覧（行）**
  - `<table class="list">` で描く。列は名前、直近の価格、直近、7日線、28日線、推移、位置、⋯ の 8 つ。
    - 名前: 組み合わせがあれば、名前の横に `ROAgg.selectionLabel(m.filters)` を小さく出す。
    - 直近の価格: `N(latest.price)`、右寄せ。
    - 直近: `when(latest.log_date)`。
    - 7日線・28日線: 矢印と `pct(change.pct)`。値はない。データが足りないときは「—」。
    - 推移: 今の `sparkline` を幅 120px で。
    - 位置: 今の `POSITION` のバッジ。停止中は「停止中」のバッジ。
    - ⋯: 今のメニュー。
  - 数字と日時の列には `font-variant-numeric: tabular-nums` を付ける。
  - 行全体を押すと `openPopup(id, { send: true })` を呼ぶ。行は `role="button"`、`tabindex="0"` にし、Enter と Space でも開く（今のタイルと同じ）。
  - 停止中の行は、表の最後の畳んだ行の後ろに、タイルと同じ条件で並べる。
  - 窓が 800px 以下のときは、表を包む `div` を `overflow-x: auto` にする。

- [ ] **Step 4: アイテムがないとき**
  - 1 つもないときは、一覧の場所に `T.addFirst` を出す。帯も出さない。
  - 停止中しかないときは、`listState.pausedOpen` を最初から true にする。文は「検索から追加するか、停止中のアイテムを押して再開してください」（`T.addOrResume` を書き換える）。

- [ ] **Step 5: 前・次**
  - 「‹ 前」「次 ›」は `ROAgg.stepItem(activeIdsInListOrder, state.openId, ∓1)` で次の id を決める。
  - その id で `openPopup(id, { send: false })` を呼ぶ。
  - 追跡中のアイテムが 1 つ以下のときは、ボタンを `disabled` にする。

- [ ] **Step 6: 確かめる**
  - `--many` の fixture で、次の画面を撮る。
    - タイル（幅 1240px で 1 段に 5 枚）
    - 一覧（20 行がほぼ 1 画面）
    - 名前順・よく動いた順
    - 停止中を開いたところ
    - 幅 760px の一覧
  - 再読み込みしても、タイルと一覧の選択、並べ替えが保たれること。
  - 前・次を 5 回押しても、fixture サーバーのログに `/open` が出ないこと（Review Focus 4）。
  - `--all-paused` で、停止中のまとまりが開いて文が出ること。停止中のアイテムを押すと「更新中…」が出て再開すること（Review Focus 3）。
  - アイテムが 1 つもない DB でも撮る（`--all-paused` の DB から全部を `removed` にする）。

Run: `node --test tests/js/*.mjs && python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add rotracker/report_assets
git commit -m "Item list: tile/row views, sorting, folded paused items, prev/next (#18)"
```

---

### Task 4: ポップアップの中身とグラフの横軸

**Files:**
- Modify: `rotracker/report_assets/report.js`（`renderDetail`、`drawCharts`、`renderStatusDetail`、`renderTop`）
- Modify: `rotracker/report_assets/report.css`

**Interfaces:**
- Consumes: Task 2 のポップアップ（`#detail`）
- Produces: なし

- [ ] **Step 1: 見出しと数字のカード**
  - 見出しの名前の横に、帯の中での位置のバッジ（`POSITION[s.band.position]`、タイルと同じ class）を出す。停止中や帯がないときは出さない。
  - 「直近」のカードで、価格の後ろに `when(s.latest.log_date)` を小さく（`small muted`）出す。カード除外のときは、今と同じく「カード除外」も添える。

- [ ] **Step 2: そのアイテムの取得の状態**
  - 詳細のいちばん下（組み合わせの表の後ろ）に 1 行足す。
    - 中身: 「最終成功 <日時>」と「直近 7 日の問題 なし／<件数> 件」
    - 問題があれば、その下に今の表の 1 行分と同じ中身（最大 5 件、「ほか N 件」）を出す。
  - 文字は `small muted`、問題の行は今の色（err と warn）にする。
  - 作り方: `renderStatusDetail` の 1 行分を関数 `statusCells(m)` にくくり出し、ここと一覧の表の両方で使う。

- [ ] **Step 3: 「取得の状態」の行を問題があるときだけ出す**
  - `renderStatusDetail(level)` は、`level === "ok"` なら何も描かない。
  - それ以外は、今と同じく開いた `details` で描く。

- [ ] **Step 4: 2 つのグラフの横軸をそろえる**
  - 取引件数のグラフを、価格のグラフと同じ線形の時刻の軸にする。
    - データは `{ x: noon(d), y: 件数 }`。
    - `min` と `max` は価格のグラフと同じ値（`noon(dates[0]) - 43200000`、`noon(end) + 43200000`）。
    - 棒の幅は 1 日の幅の約 70%。`chartArea.width / dates.length * 0.7` を `barThickness` にし、`resize` のときも計算し直す。
  - 2 つのグラフで x の目盛りの設定を共有する。
    - 同じ `ticks.callback`（`M/D`）を使う。
    - 同じ `ticks.stepSize` を使う。短期は 2 日、中長期は 14 日（ミリ秒で）。
    - 両方に `afterBuildTicks` を付け、目盛りを `noon(dates[0])` から `stepSize` ごとの値だけにする。
  - 2 つのグラフで y 軸の幅を同じにする。両方の `scales.y.afterFit` で `scale.width = 64` にする。
  - 取引件数のグラフの上に「取引件数（日ごと）」の小さな見出し（`small muted`）を置く。

- [ ] **Step 5: 確かめる**
  - `--many` の fixture で、ポップアップを撮る。
    - 短期・中長期
    - 組み合わせの表を開いたところ
    - 取得に問題があるアイテム（`--overdue`）
    - 幅 760px
  - playwright-cli の `eval` で、2 つのグラフの同じ日の x 座標の差が 1px 以下であることを確かめる（Review Focus 5）。
    - 上: `Chart.getChart(canvas).scales.x.getPixelForValue(noon(d))`
    - 下: 同じ方法
    - 短期と中長期のそれぞれで、日を 3 つ取る。
  - 取引件数の棒が縦軸の数字にかぶっていないことを、画面で確かめる。
  - 取得が全部 OK のとき（普通の fixture）、「取得の状態」の行が出ないこと。`--overdue` で出ること。

Run: `node --test tests/js/*.mjs && python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add rotracker/report_assets
git commit -m "Popup detail: position, latest time, per-item fetch status, aligned charts (#18)"
```

---

### Task 5: README の画面を新しくする

**Files:**
- Modify: `docs/images/dashboard.png`

- [ ] **Step 1: 撮り直す**
  - 普通の fixture（3 個。`--many` ではない）を幅 1280px で開く。
  - 一覧（タイル）と、レイディアントアビスグリーブ[1] のポップアップを開いた画面を撮る。
  - README には 1 枚だけ載せる。ポップアップを開いた画面にする。
  - 作り物のデータであることは、README の今の説明文のままでよい。

Run: `python3 -c "from PIL import Image; im=Image.open('docs/images/dashboard.png'); print(im.size)"`
Expected: 幅 1280 前後の画像

- [ ] **Step 2: Commit**

```bash
git add docs/images/dashboard.png
git commit -m "README image: the popup detail (#18)"
```
