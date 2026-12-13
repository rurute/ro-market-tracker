# ダッシュボード形式の画面 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** レポートを「タイル一覧 ＋ 選んだ 1 アイテムの詳細」のダッシュボードにし、数字を K・M・G で出し、文字を大きくする。計算・取得・保存は変えない。

**Architecture:** 数字の表し方と絞り込みの表示名は `aggregate.js` の純粋関数にして Node でテストする。画面（`report.js`・`report.css`）は作り直し、アイテムごとの絞り込みの状態を JS のオブジェクトに持って、タイルと詳細パネルの両方をそこから描く。`report.py` は HTML の骨組みだけを変える。

**Tech Stack:** 既存と同じ（Python 3.12 標準ライブラリ＋PyYAML、`unittest`、Node の `node --test`、Chart.js 4）。

**Spec:** `docs/superpowers/specs/2026-12-13-dashboard-design.md`（前提: `2026-12-13-ro-market-tracker-design.md`・`2026-12-13-trend-and-card-adjust-design.md`）

## Global Constraints

- 計算は変えない。`aggregate.js` の既存の関数（`summarize`・`rollingMedian`・`rollingBand`・`axisRange`・`topCombos`・`linePrice`・`filterTrades` など）の振る舞いと、既存のテストの期待値はそのまま。
- K = 1,000、M = 1,000,000、G = 1,000,000,000。1,000 未満はそのまま。それ以上は有効数字 3 桁、末尾の 0 は付けない、z は付けない。
- ツールチップは正確な値（`1,271,612,500z` の形、今の `zeny()`）。変化率は小数 1 桁の %。
- 本文 16px。タイルの直近の価格 28〜30px の太字、数字のカード 20px 程度。グラフの高さ 360px 程度。
- 矢印: ↑ 緑・↓ 赤・→ 灰。帯の位置のバッジ: 下 = 緑み、上 = 赤み、帯の中 = 灰。バッジの文言は「普段の帯より下」「帯の中・下半分」「帯の中・上半分」「普段の帯より上」。
- 更新が止まった警告は今と同じ判定（`hoursSince(...) > STALE_HOURS`、7 時間を超えたら）。
- 選んでいるアイテムは URL の `#item-<ID>` に入れる（HUMAN が採用を決めた）。絞り込みはアイテムごとに持ち、URL には入れない。
- 線の色は線の長さごとに固定（3 日線・7 日線・28 日線）。
- テストから公式サイトに接続しない。この計画では実アクセスをしない。
- コミットの末尾:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_016JZWzMJrzvkLSz2pwJ8gbM
  ```

## Review Focus

1. **`#item-<ID>` が設定に無い ID・壊れた値・空のとき**（設定からアイテムを外した後の再読み込みなど）→ 先頭のアイテムを開き、例外にならない。→ Task 2 のブラウザ確認。
2. **取引が 1 件も無いアイテム**（新しく設定に足した直後）→ タイルは「データなし」、詳細はグラフの代わりに「データなし」。小さな線・バッジは出さず、例外にならない。→ Task 2 のブラウザ確認（取引の無い ID を設定に足した DB で作る）。
3. **大きさの違う価格が同じ軸に並ぶ**（縦軸の下限 0 と上限 1.6G、または 999 と 1,000 の境目）→ 目盛りの単位は軸でそろい、「0」は単位なしで出る。→ Task 1 のテスト。
4. **取得の失敗・更新の停止があるとき**→ 見出しの行が赤（失敗・停止）または黄（直近 7 日の問題のみ）になり、状態の表が開いて出る。該当するタイルに警告の印。→ Task 2 のブラウザ確認（失敗の記録を入れた DB で作る）。
5. **アイテムが多いとき**（6 件以上）→ タイルが幅に応じて折り返し、詳細はタイルの下に 1 つだけ出る。→ Task 2 のブラウザ確認（6 アイテムの DB で作る）。

---

## ファイル構成

```
rotracker/
  report.py                 # 変更: HTML の骨組み（Task 2）
  report_assets/
    aggregate.js            # 変更: compactNumber, axisTickFormatter, selectionLabel（Task 1）
    report.js               # 書き直し（Task 2）
    report.css              # 書き直し（Task 2）
tests/js/aggregate.test.mjs # 変更（Task 1）
README.md                   # 変更（Task 2）
```

---

### Task 1: 数字の表し方と絞り込みの表示名（`aggregate.js`）

**Files:**
- Modify: `rotracker/report_assets/aggregate.js`
- Test: `tests/js/aggregate.test.mjs`

**Interfaces:**
- Produces（`module.exports` と `window.ROAgg` に追加）:
  - `compactNumber(v: number) -> string`: Global Constraints の規則。負の数は来ない前提でよいが、0 は `"0"`。丸めた結果が 1,000 に繰り上がったら次の単位にする（999,999 → `"1M"`、999,500 → `"1M"`、999,499 → `"999K"`）
  - `axisTickFormatter(tickValues: number[]) -> (v: number) => string`: 実際に描く目盛りの値すべてから決める。単位は目盛りの絶対値の最大で 1 つ決める（1e9 以上なら G、1e6 以上なら M、1e3 以上なら K、それ未満は単位なし）。小数の桁数は、0 でない各目盛りについて「`v / unit` を有効数字 3 桁に丸め、末尾の 0 を取ったときの小数の桁数」を求め、その最大とする（打ち切らない）。すべての目盛りをこの単位・この桁数で出す（どの目盛りも有効数字 3 桁より削られず、桁がそろう）。Task 2 で軸の両端の半端な目盛りを描かない（`includeBounds: false`）ので、渡される目盛りはそろった間隔の値だけになり、桁数は小さく収まる`v === 0` は `"0"`
  - `selectionLabel(sel: {refine, enchant, grade, card}, grades) -> string`: 各値は `Set` または `null`（null・空 = 条件なし）。条件が 1 つも無ければ `"すべて"`。あれば「精錬・エンチャ・超越・カード」の順に、選んだ値を「/」でつないで「・」で並べる。精錬 `+7`、エンチャ `エンチャあり` / `エンチャなし`、超越 0 は `超越なし`・それ以外は `★N`、カード `カードあり` / `カードなし`。例: `{refine: {9}, enchant: {1}, grade: {0}, card: null}` → `"+9・エンチャあり・超越なし"`、`{refine: {7, 8}, …null}` → `"+7/+8"`

- [ ] **Step 1: 失敗するテストを書く**（`tests/js/aggregate.test.mjs` に追加）
  - `compactNumber`: 0 → `"0"`、999 → `"999"`、1000 → `"1K"`、12500 → `"12.5K"`、624000 → `"624K"`、999499 → `"999K"`、999500 → `"1M"`、999999 → `"1M"`、380000000 → `"380M"`、1271612500 → `"1.27G"`、1500000000 → `"1.5G"`、1439937500 → `"1.44G"`
  - `axisTickFormatter([0, 2e8, 4e8, 6e8, 8e8, 1e9, 1.2e9, 1.26968e9])`（`axisRange([0, 1180000000])` の上限 1,269,680,000 が目盛りに入る場合）: 1.26968e9 → `"1.27G"`、1.2e9 → `"1.20G"`、2e8 → `"0.20G"`、0 → `"0"`
  - `axisTickFormatter([1.38e9, 1.4e9, 1.42e9])`: 1.38e9 → `"1.38G"`、1.4e9 → `"1.40G"`
  - `axisTickFormatter([1.2e9, 1.4e9, 1.6e9])`: 1.4e9 → `"1.4G"`
  - `axisTickFormatter([1.25e9, 1.5e9])`: 1.25e9 → `"1.25G"`、1.5e9 → `"1.50G"`
  - `axisTickFormatter([3e8, 3.5e8, 4e8])`: 3.5e8 → `"350M"`
  - `axisTickFormatter([400, 500, 800])`: 500 → `"500"`
  - `axisTickFormatter([6e4, 5e8, 1e9])`（打ち切らないことの確認）: 6e4 → `"0.00006G"`、5e8 → `"0.50000G"`
  - `selectionLabel`: 上の 2 例、全部 null → `"すべて"`、`{card: new Set([1])}`（他は null）→ `"カードあり"`、`{grade: new Set([1])}` → `"★1"`
- [ ] **Step 2: 失敗を確かめる** `node --test tests/js/aggregate.test.mjs` → 新しいテストが FAIL（関数が無い）
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 通ることを確かめる** 同じコマンド → 全件 pass（既存の 19 件を含む）
- [ ] **Step 5: コミット** `feat: K/M/G number format and selection label`

---

### Task 2: ダッシュボードの画面（`report.js`・`report.css`・`report.py`・README）

**Files:**
- Modify: `rotracker/report.py`（`<body>` の骨組み）, `rotracker/report_assets/report.js`, `rotracker/report_assets/report.css`, `README.md`
- Test: 自動テストは Task 1 と既存のもの。この Task はブラウザで確かめる

**Interfaces:**
- Consumes: Task 1 の 3 関数。既存の `summarize`・`rollingMedian`・`rollingBand`・`axisRange`・`topCombos`・`linePrice`・`filterTrades`・`dateRange`・`addDays`・`hoursSince`・`STALE_HOURS`・`I`
- Produces（画面。spec §1〜§7）:
  - `report.py` の `<body>`: `<header id="top">`（タイトル・見方の切り替え・取得の状態・更新時刻）、`<section id="status-detail">`（状態の表。`<details>`）、`<main id="tiles">`、`<section id="detail">`、データと 2 つのスクリプトは今のまま
  - 状態: `state = { view: "short" | "long", selected: item_id, filters: Map<item_id, {refine, enchant, grade, card}> }`。開いたとき、各アイテムの `filters` は `topCombos` の先頭（2 件以上あるときだけ。カードは null）、それ以外は全部 null
  - `selected` は `location.hash` の `#item-<ID>` が `data.items` にあればそれ、無ければ先頭。タイルを押したら `history.replaceState` で hash を更新し、詳細を描き直す（ページの再読み込みはしない）
  - タイル（spec §3）: 名前、装備なら `selectionLabel`、直近の価格（`compactNumber`、カード除外なら「（カード除外）」）と日時、7 日線・28 日線（値・矢印・変化率、無いときは今の「データなし」「データ X 日分」の文言）、小さな線（見方の期間の 7 日線。Chart.js でも SVG でもよい）、バッジ、問題があれば警告の印。取引が無ければ「データなし」だけ
  - 詳細（spec §4）: 名前と短期の線の関係、絞り込みのチップ（押すと `state.filters` を変え、タイルと詳細を描き直す）、数字のカード 4 つ、グラフ（縦軸の目盛りは、Chart.js の `ticks.callback(value, index, ticks)` の第 3 引数 `ticks` の値すべて（`ticks.map(t => t.value)`）を `axisTickFormatter` に渡して作った関数で出す。縦軸に `ticks: { includeBounds: false }` を指定し、軸の両端（`axisRange` の半端な min・max）には目盛りを描かない。軸の表示範囲は `axisRange` のまま変えない）、組み合わせの表（`<details>`、最初は閉じる。行を押すと今と同じく絞り込み、カードは解除）
  - 見方の切り替えは、全タイルの小さな線と詳細のグラフを描き直す
  - 線の色は `{3: …, 7: …, 28: …}` で固定。帯の点に本当の値（`real`）を持たせ、ツールチップは `real` を出す

- [ ] **Step 1: 実装する**（`report.py` の骨組み → `report.css` → `report.js` → README の「レポート」の節を新しい画面の説明に直す）
- [ ] **Step 2: テストを実行する** `python3 -m unittest discover -s tests` → OK、`node --test tests/js/aggregate.test.mjs` → fail 0
- [ ] **Step 3: ブラウザで確かめる。** スクラッチパッドに DB を作る（`data/market.db` をコピーし、コピーに対して `write_report` を呼ぶ）。ローカルの HTTP サーバー経由で playwright-cli で開き（`file://` は使えない）、`resize 1280 800`、拡大率 100% で次を確かめる。スクリーンショットを撮って目で見る
  - 3 アイテムのタイルが、見出しの行と一緒にスクロールせずに最初の画面に収まる（`getBoundingClientRect().bottom <= 800` をタイル全部で確かめる）
  - タイルを押すと詳細が切り替わり、`location.hash` が `#item-<ID>` になる。その URL で再読み込みすると同じアイテムが開く
  - `#item-999999`・`#item-abc`・hash なしで開くと先頭のアイテムが開き、コンソールにエラーが無い
  - アイテム A で絞り込みを変え、B に切り替えて A に戻ると、A の絞り込みが残っている。B を選んでも A のタイルの数字は変わらない
  - 「中長期」に切り替えると、タイルの小さな線と詳細のグラフが変わる。7 日線の色は短期と同じ
  - 縦軸の目盛りが K・M・G で、同じ軸で単位と桁がそろっている。目盛りの値がすべて間隔の倍数で（`Chart.getChart(canvas).scales.y.ticks` の隣り合う差が等しい）、`0.000G` のように値が消えた目盛りが無い。点のツールチップが正確な値（`z` 付きのカンマ区切り）
  - Review Focus 2・4・5: 取引の無い ID（例 1）を加えた 6 アイテムの設定と、失敗の `fetch_runs` を 1 件入れたコピーの DB で作ったレポートで、「データなし」のタイル、赤い見出しの行と開いた状態の表、タイルの警告の印、タイルの折り返しを確かめる
  - コンソールに、favicon の 404 以外のエラーが無い
- [ ] **Step 4: コミット** `feat: dashboard layout with tiles, detail panel and K/M/G numbers`

---

## レビューの記録

Codex（`codex exec`、read-only、ephemeral）による独立レビュー。要求源は承認済みの spec（承認時の HEAD e0428f6。その後の spec の変更は「レビューの記録」節への HUMAN の判断と承認の 2 行だけ）。Codex 側に MCP サーバの設定はなく、どの回も起動ログは clean だった。run directory は `.ai/v01-run/` の下（git 管理外）。

| 回 | run directory | 対象 HEAD | 比較元 | verdict | 採用 |
|---|---|---|---|---|---|
| 1 | `20261213-135125-plan` | e5e3c99 | なし（新規の文書） | CHANGES_REQUESTED | 採用（0・A〜D を満たす） |
| 2 | `20261213-135305-plan` | 8e4f9dc | e5e3c99 | CHANGES_REQUESTED | 採用（0・A〜D を満たす） |
| 3 | `20261213-135519-plan` | cd11c3f | 8e4f9dc | CHANGES_REQUESTED | 採用（0・A〜D を満たす） |
| 4 | `20261213-135730-plan` | 929d04a | cd11c3f | APPROVE | 採用（0・A〜D を満たす） |

- 直した D: F1（縦軸の目盛りの小数の桁数）。同じ箇所で 3 回続けて D になった。
  - 1 回目: 間隔の大きさだけで桁数を決めていて、1.25G が 1.3G になった → 間隔を正確に表せる桁数にした。
  - 2 回目: 軸の両端の半端な目盛り（1.27G）が 1.3G になった → 手順どおり HUMAN に報告。HUMAN の指示で、描く目盛りの値すべてから桁数を決める形にした。
  - 3 回目: 3 桁の打ち切りで、半端な下端（0.00006G）が 0.000G になった → HUMAN に報告。HUMAN の指示で、両端の半端な目盛りを描かない（`includeBounds: false`、軸の範囲は変えない）ことにし、打ち切りもやめた。
- S・H: なし。
- 残る限界: レビュアはブラウザでの表示を試していない。
- APPROVE は、計画が要求源と整合しているというレビュアの判定である。実装済み・テスト成功・HUMAN の承認のどれでもない。
- HUMAN の工程承認: 「計画OK、Nativeで進めてください」（2026-12-13、承認時の HEAD 333d3b0）
