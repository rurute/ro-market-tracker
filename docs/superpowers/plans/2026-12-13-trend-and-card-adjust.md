# トレンド表示とカード除外価格 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 既存の `rotracker` に、カードとエンチャントの区別、カード除外価格（取り込み時に 1 回だけ計算）、短期・中長期の移動中央値の線と要約、外れ値に強い帯と縦軸、装備の組み合わせ表を加える。

**Architecture:** 取り込み時に `normalize` が `has_card`・`has_enchant` を付け、カード付きの取引は `card_status = 'pending'` で保存する。`fetch` の最後に新しいモジュール `cards.py` が `pending` と `fetch_failed` の取引を処理して、カード除外価格を保存する（新規・移行・やり直しを同じ経路で扱う）。レポートは取引ごとに必要な値を埋め込み、計算はすべて `aggregate.js` の純粋関数で行う（Node でテスト）。`report.js` は描画だけを担う。

**Tech Stack:** 既存と同じ（Python 3.12 の標準ライブラリ＋PyYAML、`unittest`、Node の `node --test`、Chart.js 4）。

**Spec:** `docs/superpowers/specs/2026-12-13-trend-and-card-adjust-design.md`（元の spec は `docs/superpowers/specs/2026-12-13-ro-market-tracker-design.md`）

## Global Constraints

- 既存の制約はすべて引き継ぐ（venv なし、テストは `unittest`、テストから公式サイトに接続しない、時刻は日本時間の `YYYY-MM-DDTHH:MM:SS`、コミットの末尾の 2 行）。
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_016JZWzMJrzvkLSz2pwJ8gbM
  ```
- 名前検索 API: `https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name=<URL エンコードした名前>`（`urllib.parse.quote(name, safe="")`）。
- カードの判定: スロットの名前が `カード` で終わる。
- `card_status` の値: `none`・`ok`・`not_found`・`no_trades`・`fetch_failed`・`invalid`・`pending`。やり直すのは `pending` と `fetch_failed` だけ。
- 複数カードの優先順: `fetch_failed` → `not_found` → `no_trades` → 計算（`ok` か `invalid`）。
- カードの相場: 調べる時点（`fetch` の開始時刻）から見て直近 7 日の単価の中央値。7 日以内に無ければ全件の中央値。1 回の `fetch` の中では同じカードを使い回す。
- カード除外価格 = 単価 − Σ カードの相場（同じカード 2 枚なら 2 回引く）。0 以下は `invalid`。
- 公式サイトへのリクエストの間は 2 秒（カードの検索と取得も含む）。失敗時のリトライは 1 回（`fetch_trades` と同じ）。
- 線に使う価格: カードなし → 単価。カードありで `ok` → カード除外価格。カードありでそれ以外 → 線・要約・帯・組み合わせの件数に入れない。
- パーセンタイル: 小さい順に並べ、位置 `(n − 1) × p` を線形補間（PERCENTILE.INC）。1 件ならその値。
- 見方: 短期 = 直近 14 日・3 日線と 7 日線、中長期 = 直近 90 日・7 日線と 28 日線。既定は短期。
- 窓に入る取引が 5 件未満の日は線の点を薄く。矢印のしきい値は ±2%（+2% を超えれば ↑、−2% 未満で ↓）。
- 縦軸: P2〜P98 に `(hi − lo) × 10%` の余白。`hi == lo` なら余白 `max(hi × 10%, 1)`。下限は 0 未満にしない。
- 組み合わせ: (精錬値, エンチャント, 超越段階)。表は最大 8 行。開いたときは、線に使う取引の件数が最多の組み合わせを選ぶ。カードの絞り込みは最初は空（＝両方）。
- 公式サイトへの実アクセスは Task 6 の 1 回の `fetch` だけ（2 アイテム＋カード 2 種の検索と取得で、最大 6 リクエスト、リトライで最大 12）。

## Review Focus

1. **URL に使えない文字を含むカード名**（`[LoVA] 真化キマカード` の角かっこ・空白・全角）→ 名前を URL エンコードして検索できる。→ Task 2 のテスト。
2. **名前検索やカードの取得で、サイトが HTML を返す・つながらない**→ その取引は `fetch_failed` で次回やり直す。他の取引と、アイテムの取得結果・終了コードは影響を受けない。→ Task 2・Task 3 のテスト。
3. **前の版で作った実際の DB（`data/market.db`）を開く**→ 列とテーブルが 1 回だけ追加され、2 回目以降の `connect` でもエラーにならない。カード付きの既存行は `pending`。→ Task 1 のテスト。
4. **絞り込みが細かく、直近 7 日に線に使える取引が無いアイテム**→ 要約の各項目は、それぞれの窓（7 日線・28 日線・普段の価格帯）で取引が無いものだけ「データなし」になり、`NaN` や例外にならない。28 日線は 8 日以上前の取引から値が出ることがある。グラフは、表示期間に点（線に使えない取引も含む）が 1 つでもあれば描き、何も無いときだけ「データなし」。→ Task 4 のテスト。
5. **カードの相場が装備の単価より高い取引**（安い装備に高いカード、または名前の取り違え）→ `invalid` で線から外れ、点だけ残る。→ Task 2 のテスト。

---

## ファイル構成

```
rotracker/
  normalize.py   # 変更: is_card_name(), Trade に has_card / has_enchant（Task 1）
  db.py          # 変更: 列の追加と移行、card_items テーブル（Task 1）
  cards.py       # 新規: カード ID の解決、相場、pending の処理（Task 2）
  cli.py         # 変更: fetch の後に price_pending_cards を呼ぶ（Task 3）
  report.py      # 変更: 埋め込む取引の形（Task 3）
  report_assets/
    aggregate.js # 変更: 計算の関数を追加（Task 4）
    report.js    # 書き直し: 見方・要約・線・帯・組み合わせ表（Task 5）
    report.css   # 変更（Task 5）
tests/
  test_normalize.py test_db.py test_cards.py（新規） test_fetch.py test_report.py
  js/aggregate.test.mjs
  fixtures/search_name_tris_card.json  # 既存
README.md        # 変更（Task 6）
```

---

### Task 1: カードとエンチャントの区別、DB の列と移行

**Files:**
- Modify: `rotracker/normalize.py`, `rotracker/db.py`
- Test: `tests/test_normalize.py`, `tests/test_db.py`

**Interfaces:**
- Produces:
  - `normalize.is_card_name(name: str | None) -> bool`: 空でなく `カード` で終わる
  - `Trade` に `has_card: int`・`has_enchant: int` を末尾に追加する（0/1）。`normalize_trade` が `card1`〜`card4` から計算する。重複除去のキー（`_key_hash` の項目）は変えない
  - `trades` の列を追加する: `has_card INTEGER NOT NULL DEFAULT 0`、`has_enchant INTEGER NOT NULL DEFAULT 0`、`card_value REAL`、`adjusted_unit_price REAL`、`card_status TEXT NOT NULL DEFAULT 'none'`
  - `card_items` テーブル: `name TEXT PRIMARY KEY, item_id INTEGER, looked_up_at TEXT NOT NULL`
  - `insert_trades` は、`has_card == 1` の行を `card_status = 'pending'`、それ以外を `'none'` で入れる
  - `connect` の移行: `PRAGMA table_info(trades)` で列が無ければ `ALTER TABLE ... ADD COLUMN` で足し、その場で既存の全行の `has_card`・`has_enchant` を `card1`〜`card4` から計算し、`has_card = 1` の行を `pending` にする。列が揃っていれば何もしない
  - 定数 `CARD_STATUS_RETRY = ("pending", "fetch_failed")`

- [ ] **Step 1: 失敗するテストを書く**
  - `test_normalize.py`
    - `test_is_card_name`: `"トリスカード"`・`"[LoVA] 真化キマカード"` → True。`"豪傑"`・`"Def100%無視"`・`""`・`None` → False
    - `test_has_card_and_enchant`: `card3="極限の魔力"` → `has_card == 0`・`has_enchant == 1`。`card1="トリスカード", card4="豪傑"` → 両方 1。全部 null → 両方 0
    - `test_key_unchanged_by_new_fields`: 既存の `sample_row()` のキーのハッシュ部分が、この Task の前と同じ値であること。期待値は `"d1faea1823daf91846c6b3971b933ceca289e470f7b82f97eb7b023c7483fd71:0"`（この計画を書いた時点の実装で計算した値。既存の DB のキーが変わらないことの確認）
  - `test_db.py`
    - `test_new_columns_and_pending`: `item_470469.json` を入れる → `has_card = 1` の行は 2 件で `card_status = 'pending'`。`has_enchant = 1` の行は 46 件（fixture をこの規則で数えた値。カード付きの 2 行も、同じ取引にエンチャントが付いているので含まれる）。それ以外は `'none'`
    - `test_migrates_old_db`: 前の版のスキーマ（この Task の前の `_SCHEMA` を、テストの中に文字列で持つ）で DB を作り、`card1="トリスカード"` の行と `card3="豪傑"` の行を入れる → `connect` で開くと、列が増え、前者は `has_card=1`・`pending`、後者は `has_enchant=1`・`none`
    - `test_migration_idempotent`: 同じ DB を 2 回 `connect` してもエラーにならず、値も変わらない
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_normalize tests.test_db -v` → FAIL（関数・列が無い）
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 実行して通ることを確かめる** `python3 -m unittest discover -s tests -v` → 全件 OK（既存のテストも）
- [ ] **Step 5: コミット** `feat: classify cards vs enchants and migrate trades table`

---

### Task 2: カードの相場とカード除外価格（`cards.py`）

**Files:**
- Create: `rotracker/cards.py`
- Test: `tests/test_cards.py`

**Interfaces:**
- Consumes: `fetch_trades`・`FetchError`・`http_get`・`USER_AGENT`（api）、`normalize_trade`・`BadTradeRow`・`is_card_name`（normalize）、`CARD_STATUS_RETRY` と `card_items`（db）
- Produces:
  - `SEARCH_URL = "https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name={name}"`
  - `search_card_id(name: str, get, sleep) -> int | None`: `SEARCH_URL.format(name=quote(name, safe=""))` を取得する。JSON の配列の中から `item_name == name` のものを選び、`make_flag == "0"` を優先し、それでも複数なら最初のもの。無ければ `None`。`"none"` も `None`。通信・JSON の失敗は 1 回やり直してから `FetchError`（`fetch_trades` と同じ規則。共通の部分は api の関数を使い回してよい）
  - `resolve_card_id(conn, name: str, now: str, get, sleep) -> int | None`: `card_items` にあればそれを返す（`item_id` が NULL なら `None`）。無ければ `search_card_id` を呼び、結果（`None` も）を `card_items` に保存する。`FetchError` は保存せずにそのまま投げる
  - `card_market_price(card_id: int, now: str, get, sleep) -> float | None`: `fetch_trades(card_id, ...)` の行を正規化し（壊れた行は飛ばす）、`now` の 7 日前以降（`log_date >= now − 7 日`）の単価の中央値。無ければ全件の中央値。0 件なら `None`
  - `price_pending_cards(conn, now: str, get=http_get, sleep=time.sleep, interval: float = 2.0) -> dict[str, int]`: `card_status IN ('pending', 'fetch_failed')` の行を処理して更新し、更新後の状態ごとの件数を返す
    - HTTP の前には毎回 `sleep(interval)` を入れる（アイテムの取得の直後に呼ばれるため、最初の 1 回も入れる）
    - 1 回の呼び出しの中で、カード名ごとの結果（相場か状態）を使い回す。同じカードの取引履歴は 1 回しか取得しない
    - カードごとの結果: ID が `None` → `not_found`、相場が `None` → `no_trades`、`FetchError` → `fetch_failed`
    - 取引ごとに優先順で状態を決める。すべて取れたら `card_value = Σ 相場`（枚数分）、`adjusted_unit_price = unit_price − card_value`、0 以下なら `invalid`（`adjusted_unit_price` は NULL）
    - `ok` 以外では `card_value`・`adjusted_unit_price` を NULL にする
    - 戻り値の辞書には、状態ごとの件数に加えて `checked`（処理した取引の数）、`searches`（名前検索 API を呼んだカードの数）、`lookups`（カードの取引履歴 API を呼んだカードの数）を入れる

- [ ] **Step 1: 失敗するテストを書く** `tests/test_cards.py`（偽の `get` は URL で分岐する。検索 URL なら名前ごとの応答、取引履歴 URL ならカード ID ごとの応答）
  - `test_search_exact_match`: `search_name_tris_card.json` を返す → `search_card_id("トリスカード")` は `300585`。`"トリスカードの欠片"` の完全一致は `1001837`。`"トリス"` は `None`（完全一致なし）
  - `test_search_url_encodes_name`: `"[LoVA] 真化キマカード"` で呼ばれた URL が `"https://rotool.gungho.jp/item/prediction_conversion_search_name/?item_name=" + urllib.parse.quote("[LoVA] 真化キマカード", safe="")` と一致する
  - `test_card_price_7day_median_and_fallback`: カードの取引 `[(now−1日, 100), (now−2日, 300), (now−3日, 200), (now−10日, 1000)]` → 200。7 日以内が無い `[(now−10日, 100), (now−12日, 300)]` → 200。`"none"` → `None`
  - `test_price_ok_two_same_cards`: 単価 1000、`card1 = card2 = "トリスカード"`、相場 100 → `ok`、`card_value = 200`、`adjusted_unit_price = 800`
  - `test_not_found_and_no_trades`: 検索で完全一致なし → `not_found`。カードの取引履歴が `"none"` → `no_trades`
  - `test_fetch_failed_then_retried`: 1 回目の呼び出しでは検索が 2 回とも HTML → `fetch_failed`、`card_items` に保存しない。2 回目の呼び出しで正常 → `ok`
  - `test_invalid_when_card_exceeds_price`: 単価 100、相場 500 → `invalid`、`adjusted_unit_price` は NULL
  - `test_mixed_status_precedence`: 2 枚で `not_found` と `fetch_failed` → `fetch_failed`。`not_found` と `no_trades` → `not_found`
  - `test_card_fetched_once_per_run`: 同じカードの取引が 3 件 → カードの取引履歴の URL は 1 回だけ呼ばれ、戻り値の `lookups == 1`、`checked == 3`。`card_items` にあるカードは検索 URL を呼ばない（`searches == 0`）
  - `test_lookup_count_two_distinct_cards`: 1 件の取引に別々のカードが 2 枚 → `lookups == 2`、`checked == 1`
  - `test_settled_rows_not_rechecked`: `ok`・`not_found` の行は、次の呼び出しで `get` を呼ばない
  - `test_sleep_before_each_request`: `sleep` が HTTP の回数と同じ回数、`2.0` で呼ばれる（リトライの 5 秒は別に数える）
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_cards -v` → FAIL
- [ ] **Step 3: `cards.py` を実装する**
- [ ] **Step 4: 実行して通ることを確かめる** `python3 -m unittest discover -s tests -v` → 全件 OK
- [ ] **Step 5: コミット** `feat: card-adjusted prices looked up once per trade`

---

### Task 3: `fetch` への組み込みと、レポートに埋め込む形

**Files:**
- Modify: `rotracker/cli.py`, `rotracker/report.py`
- Test: `tests/test_fetch.py`, `tests/test_report.py`

**Interfaces:**
- Consumes: `price_pending_cards`（2）
- Produces:
  - `cli._cmd_fetch`: **`run_fetch` を呼ぶ前に** `started = now()` を取り（spec §2「その `fetch` の開始時刻」）、`run_fetch` の後、`write_report` の前に `price_pending_cards(conn, started, get=get, sleep=sleep)` を呼ぶ。例外は捕まえてログに出し、取得の結果（終了コード）には影響させない。結果を 1 行 INFO で出す: `cards: checked=<件数> searches=… lookups=… ok=… not_found=… no_trades=… fetch_failed=… invalid=…`
  - `cli.main` にテスト用の引数 `_now: Callable[[], str] | None = None` を足す（既定は `now_jst`）。`_get`・`_sleep` と同じ扱い
  - `build_report_data` の取引の形を変える: `[log_date, unit_price, item_count, refining_level, has_card, has_enchant, grade_level, adjusted_unit_price_or_null, card_status]`。`aggregate.js` と `report.js` はこの添字を使う（Task 4・5）。他のキーは変えない

- [ ] **Step 1: 失敗するテストを書く**
  - `test_fetch.py`
    - `test_cli_fetch_prices_cards`: `FixtureGet` を拡張し、検索 URL には `search_name_tris_card.json`、それ以外の名前には `"none"`、カードの取引履歴 URL には固定の 1 件を返す。`470469` を取得すると、`トリスカード` の付いた行が `ok`、`[LoVA] 真化キマカード` の付いた行が `not_found` になり、終了コードは 0
    - `test_cli_card_lookup_failure_does_not_change_exit`: 検索が常に HTML → カード付きの行は `fetch_failed`、終了コードは 0
    - `test_cli_card_price_uses_fetch_start_time`: `_now` が 1 回目に `2026-12-13T12:00:00`、2 回目以降に `2026-12-21T12:00:00` を返す。カードの取引は `2026-12-07T00:00:00` の 100 と `2026-11-01T00:00:00` の 1000 の 2 件 → 開始時刻から 7 日以内の 100 が使われ、`card_value == 100`（遅い時刻を使うと全件の中央値 550 になる）
    - `test_cli_logs_card_counts`: ログに `cards: checked=` と `lookups=` を含む行がある
  - `test_report.py`
    - `test_build_data_from_fixtures` の最後の取引の期待値を、新しい形 `["2026-12-13T10:55:39", 630000.0, 20, 0, 0, 0, 0, None, "none"]` に変える
    - `test_trade_tuple_has_adjusted_price`: `adjusted_unit_price = 800.0`・`card_status = 'ok'` にした行が、添字 7 と 8 に出る
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_fetch tests.test_report -v` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 実行して通ることを確かめる** `python3 -m unittest discover -s tests -v` → 全件 OK
- [ ] **Step 5: コミット** `feat: price pending cards during fetch and embed adjusted prices`

---

### Task 4: 集計の関数（`aggregate.js`）

**Files:**
- Modify: `rotracker/report_assets/aggregate.js`
- Test: `tests/js/aggregate.test.mjs`

**Interfaces:**
- Consumes: Task 3 の取引の形（添字 0〜8）
- Produces（すべて `module.exports` と `window.ROAgg` に出す。既存の `hoursSince`・`STALE_HOURS`・`dailyStats` は残す）:
  - `linePrice(t) -> number | null`: カードなし → `t[1]`。カードありで `t[8] === "ok"` → `t[7]`。それ以外 → `null`
  - `quantile(sortedValues, p) -> number | null`: PERCENTILE.INC。空なら `null`
  - `filterTrades(trades, {days, refine, card, enchant, grade}, nowIso)`: 既存の関数を新しい添字に合わせる（`card` は `t[4]`、`enchant` は `t[5]`、`grade` は `t[6]`、`refine` は `t[3]`）。`null` は条件なし
  - `rollingMedian(trades, windowDays, dates) -> [{date, value, n, faint}]`: `dates`（`"YYYY-MM-DD"` の配列）の各日について、`date − (windowDays − 1)` 日〜`date` の取引の `linePrice` の中央値。線に使えない取引は数えない。最初の取引の日から `windowDays − 1` 日たっていない日は `value: null`。`n < 5` なら `faint: true`
  - `trendChange(valueNow, valueBefore) -> {pct, arrow} | null`: どちらかが `null` なら `null`。`pct = (now − before) / before × 100`。`pct > 2` → `"↑"`、`pct < −2` → `"↓"`、それ以外 → `"→"`
  - `bandPosition(x, prices) -> "below" | "lower" | "upper" | "above" | null`: spec §5 の不等号どおり。`prices` が空か `x` が `null` なら `null`
  - `axisRange(prices) -> {min, max} | null`: spec §6 のとおり
  - `topCombos(trades, limit = 8) -> [{refine, enchant, grade, count, median}]`: 線に使える取引だけを (refine, enchant, grade) でまとめ、件数の降順（同数なら精錬値の昇順、次にエンチャント、超越段階の昇順）
  - `summarize(trades, generatedIso) -> {latest, line7, line28, short, band}`:
    - `latest`: 線に使える取引のうち最新の `{log_date, price, adjusted: bool}`。無ければ `null`
    - `line7` / `line28`: `{value, before, change, missing, historyDays}`。`value` は基準日（`generatedIso` の日付）の N 日移動中央値、`before` は基準日の 7 日前の値、`change` は `trendChange`。`missing` は `value` が無い理由で、`"history"`（最初の取引から N 日たっていない）、`"empty"`（窓に線に使える取引が無い）、値があれば `null`。`historyDays` は、線に使える最初の取引の日から基準日までの日数（両端を含む。取引が無ければ 0）
    - `short`: 基準日の 3 日線と 7 日線の差 `{pct}`。どちらかが無ければ `null`
    - `band`: 基準日から直近 7 日の線に使える取引の `{q1, median, q3, position}`。取引が無ければ `null`

- [ ] **Step 1: 失敗するテストを書く** `tests/js/aggregate.test.mjs`（取引を作る補助関数を新しい形に合わせる。既存のテストも新しい添字に直す）
  - `quantile`: `[1,2,3,4]` の 0.25 → 1.75、0.5 → 2.5、`[5]` の 0.25 → 5、`[]` → `null`
  - `linePrice`: カードなし → 単価。カードありで `ok` → 調整後。カードありで `pending`・`not_found` → `null`
  - `rollingMedian`: 3 日窓で 12/01〜12/03 に `[10]`、`[20, 40]`、`[30]` → 12/03 の値は 25（偶数件は平均）。最初の取引が 12/01 なら 12/02 の 3 日線は `null`。窓に 4 件 → `faint: true`、5 件 → `false`
  - `trendChange`: `(102.1, 100)` → `↑`、`(102, 100)` → `→`、`(97.9, 100)` → `↓`、`(null, 100)` → `null`
  - `bandPosition`: `prices = [1,2,3,4,5]`（Q1 2、中央値 3、Q3 4）で、`1.9` → `below`、`2` → `lower`、`3` → `upper`、`4` → `upper`、`4.1` → `above`。`prices = [5,5,5]` で `5` → `upper`
  - `axisRange`: `[100]` → `{min: 90, max: 110}`。`[0, 0]` → `{min: 0, max: 1}`。`1..100` の 100 個 → P2 = 2.98、P98 = 98.02、余白 9.504 なので `{min: 0, max: 107.524}`（下限は 0 で止まる。浮動小数の比較は 1e-9 の誤差を許す）
  - `topCombos`: (+7, なし, 0) が 3 件、(+0, なし, 0) が 2 件、カードありで `pending` の (+9, なし, 0) が 5 件 → 先頭は +7（`pending` は数えない）、2 行
  - `summarize`（基準日 `2026-12-20T12:00:00`）
    - 12/01〜12/20 に 1 日 1 件。12/13 以前は 100、12/14 以降は 110 → `line7 = {value: 110, before: 100, change: {pct: 10, arrow: "↑"}}`、`short = {pct: 0}`、`band = {q1: 110, median: 110, q3: 110, position: "upper"}`、`latest.price == 110`、`line28.value == null`（最初の取引から 28 日たっていない）
    - 11/01〜11/30 に 1 日 1 件で価格 100、12 月は取引なし → `band == null`、`line7.value == null`・`line7.missing == "empty"`、`line28.value == 100`（12/20 の 28 日窓 11/23〜12/20 に 11/23〜11/30 の 8 件）、`latest.price == 100`。例外を出さない
    - 上と同じ取引で基準日を `2026-12-29T12:00:00` にする → `line28.value == null`・`line28.missing == "empty"`（59 日たっているが窓 12/02〜12/29 に取引なし）
    - 1 つ目のケース（12/01〜12/20）では `line28.missing == "history"`・`line28.historyDays == 20`
- [ ] **Step 2: 実行して失敗を確かめる** `node --test tests/js/aggregate.test.mjs` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 実行して通ることを確かめる** 同じコマンド → 全件 OK
- [ ] **Step 5: コミット** `feat: rolling medians, trend, band position, axis and combos`

---

### Task 5: 画面（`report.js`・`report.css`）

**Files:**
- Modify: `rotracker/report_assets/report.js`, `rotracker/report_assets/report.css`
- Test: 自動テストは Task 4 の関数で担う。この Task はブラウザで確かめる

**Interfaces:**
- Consumes: Task 4 の関数、Task 3 の取引の形
- Produces（画面の仕様。spec §4〜§7）:
  - 先頭の状態表示（生成時刻・更新が止まっている警告・最終成功・直近 7 日の問題）は今のまま
  - 期間のボタンを「短期」「中長期」に置き換える（既定は短期）
  - アイテムごとに、絞り込み（精錬値・カード・エンチャント・超越段階。値が 1 種類なら出さない）、組み合わせの表（最大 8 行。行を押すと、その精錬値・エンチャント・超越段階に絞り込み、カードの絞り込みは解除する）、要約、グラフ
  - 要約は `summarize` の結果を、spec §5 の文言で出す。線の値が無いときは `missing` で出し分ける: `"history"` なら「28 日線: データ X 日分（28 日分たまると表示）」（X は `historyDays`。7 日線も同じ形）、`"empty"` なら「データなし」（spec §5）。帯の位置は「下」「帯の中の下半分」「帯の中の上半分」「上」
  - グラフ: 2 本の移動中央値の線（`faint` の点は薄く）、日ごとの 7 日窓の 25〜75% の帯、点（カードなし・カード除外価格・除外価格なしのカード付きの 3 色）、縦軸は `axisRange`、範囲外の点は端に別の形で描き、ツールチップで本当の価格を出す。下段は日別の取引件数
  - 開いたときの絞り込みは `topCombos` の先頭

- [ ] **Step 1: 実装する**
- [ ] **Step 2: テストを実行する** `python3 -m unittest discover -s tests -v` と `node --test tests/js/aggregate.test.mjs` → 全件 OK
- [ ] **Step 3: ブラウザで確かめる。** 2 つの fixture に、`トリスカード` の行を `ok`（相場は適当な値）にした DB で `out/report.html` を作り、ローカルの HTTP サーバー経由で playwright-cli で開く（`file://` は使えない）。スクリーンショットを撮り、次を確かめる
  - 時間の宝石の要約に、7 日線の変化と ↑/→/↓、帯の位置が出ている。28 日線は「データ X 日分」と出ている（`missing == "history"` の表示）
  - 生成時刻を `2027-01-20T12:00:00` にした同じ DB のレポートで、7 日線と 28 日線が「データなし」と出る（`missing == "empty"` の表示。fixture の最後の取引は 12/13 なので、28 日窓 12/24〜1/20 にも取引が無い）
  - グリーブは最初から +7 に絞り込まれ、縦軸が数億の範囲になって線が読める
  - 「中長期」に切り替えると線と期間が変わる
  - 組み合わせの表の行を押すと絞り込みが変わる
  - コンソールに、favicon の 404 以外のエラーが無い
- [ ] **Step 4: コミット** `feat: short/long views, summary, robust band and combo table`

---

### Task 6: 実際の DB での確認と README

**Files:**
- Modify: `README.md`

- [ ] **Step 1: README を直す。** 「レポート」の節を、見方（短期・中長期）、要約の読み方（矢印の ±2%、帯の位置）、カードとエンチャントの区別、カード除外価格（取り込み時に 1 回だけ計算、抜く費用は数えない、状態の意味）に合わせる
- [ ] **Step 2: 実際の DB の移行を確かめる。** `data/market.db` をスクラッチパッドにコピーし、コピーに対して `python3 -m rotracker report --db <コピー> --out <スクラッチパッド>/r.html` を実行する。列が追加され、カード付きの 2 行が `pending` になることを `sqlite3` で確かめる
- [ ] **Step 3: 実地で 1 回取得する（この計画で唯一の実アクセス）。** `scripts/run-fetch.sh` を実行し、終了コードが 0 であること、ログの `cards:` の行で 2 件が処理されたこと（`トリスカード` は `ok` か `no_trades`、`[LoVA] 真化キマカード` は結果をそのまま記録）を確かめる
- [ ] **Step 4: レポートを Windows のブラウザで開き、ユーザーに見てもらえる状態にする**（`cmd.exe /c start` で `out/report.html`）
- [ ] **Step 5: コミット** `docs: README for trend view and card-adjusted prices`

---

## レビューの記録

Codex（`codex exec`、read-only、ephemeral）による独立レビュー。要求源は承認済みの spec（承認時の HEAD 2cbffda）。承認の後に spec へ加えた変更は、「レビューの記録」節への承認の 1 行だけ。Codex 側に MCP サーバの設定はなく、どの回も起動ログは clean だった。run directory は `.ai/v01-run/` の下（git 管理外）。

| 回 | run directory | 対象 HEAD | 比較元 | verdict | 採用 |
|---|---|---|---|---|---|
| 1 | `20261213-130939-plan` | 699f3f4 | なし（新規の文書） | CHANGES_REQUESTED | 採用（0・A〜D を満たす） |
| 2 | `20261213-131204-plan` | 7e991a9 | 699f3f4 | CHANGES_REQUESTED | 採用（0・A〜D を満たす） |
| 3 | `20261213-131403-plan` | 0455350 | 7e991a9 | APPROVE | 採用（0・A〜D を満たす） |

- 直した D
  - F1: カードの相場の基準時刻が、`fetch` の開始ではなく取得の後の時刻になっていた → 開始時刻を先に取って渡す。時計を進めるテストを足した
  - F2: 直近 7 日に取引が無いとき、要約の全項目とグラフを「データなし」にしていた → 窓ごとに判定し、グラフは点があれば描く
  - F3: 縦軸と要約のテストの期待値を、実装の関数から求めていた。要約のテストの履歴が短かった → 期待値をリテラルにし、日付つきの入力にした
  - F4: spec が求めるカードの相場を調べた件数を、戻り値とログに出していなかった → `searches`・`lookups` を足し、テストを加えた
  - F5（2 回目）: 「データがまだたまっていない」と「窓に取引が無い」を区別していなかった → `missing` で出し分け、両方をテストとブラウザで確かめる
- S・H: なし。
- 残る限界: レビュアは Python のテスト（一時ファイルを作る）、実際の取得、移行の実行、ブラウザでの表示を試していない。実際の取得のリクエスト数も確かめていない。
- APPROVE は、計画が要求源と整合しているというレビュアの判定である。実装済み・テスト成功・HUMAN の承認のどれでもない。
- HUMAN の工程承認: 「計画OK、Nativeで進めてください」（2026-12-13、承認時の HEAD 32be940）
