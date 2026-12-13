# RO 相場トラッカー 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 設定したアイテムの露店取引を RO 公式ツールの JSON API から定期取得して SQLite に貯め、価格推移の HTML を生成する CLI を作る。

**Architecture:** Python パッケージ `rotracker`。設定の読み込み → API 取得 → 正規化とキー付け → SQLite への挿入と取りこぼしの判定 → 実行記録、を `fetch` が順に行い、最後に `report` が DB から 1 ファイルの HTML（データ埋め込み、Chart.js は CDN）を書く。定期実行は Windows タスクスケジューラから `wsl.exe` でシェルスクリプトを起動する。

**Tech Stack:** Python 3.12（WSL の Ubuntu のシステムの python3）、標準ライブラリ（`urllib`・`sqlite3`・`json`・`hashlib`・`logging`・`unittest`）、PyYAML 6（システムに導入済み）、Chart.js 4（CDN）、集計 JS のテストに Node（`node --test`）、登録用に PowerShell 5。

**Spec:** `docs/superpowers/specs/2026-12-13-ro-market-tracker-design.md`

## Global Constraints

- venv は作らない。この WSL では `python3 -m venv` が ensurepip なしで失敗し、pip も pytest も無い。システムの `python3` と導入済みの PyYAML だけで動かす。テストは `unittest`。
- 依存は PyYAML だけ（spec「依存はできるだけ少なくする」）。
- API: `https://rotool.gungho.jp/item_trade_log_filtered_search/?item_id=<ID>&make_flag=0`。絞り込みパラメータは使わない。
- User-Agent は `ro-market-tracker/0.1`（個人情報を入れない）。
- アイテム間は 2 秒空ける。失敗時のリトライは 1 回まで。
- 満杯の応答は 1000 件。
- 時刻はすべて日本時間の `YYYY-MM-DDTHH:MM:SS` 文字列（`log_date` も `run_started_at` も）。文字列の大小比較で時刻順になる。
- 取りこぼしの判定の値: `none`・`possible_gap`（表示「欠落の可能性」）・`ambiguous_boundary`（表示「境界があいまい」）。
- ファイルの置き場所: `config.yaml`（git 管理）、`data/market.db`・`out/report.html`・`logs/YYYY-MM-DD.log`（git 管理外。`.gitignore` 済み）。
- テストから公式サイトに接続しない。HTTP は `get: Callable[[str], bytes]` を差し替える。
- コミットの末尾に次の 2 行を付ける:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_016JZWzMJrzvkLSz2pwJ8gbM
  ```

## Review Focus

1. **設定ファイルの書き間違い**（ファイルが無い、`items` が無い、ID が文字列、ID の重複）→ 何が悪いかを 1 行で示し、終了コード 2 で止まる。取得は 1 件も始めない。→ Task 1 のテスト。
2. **PC の復帰直後などでネットワークが全滅**→ 全アイテムが `error` として記録され、それでも `report` は書かれて、先頭に失敗が出る。終了コードは 1。→ Task 5 のテスト。
3. **存在しない ID、またはサイトが HTML（メンテナンス画面など）を返す**→ JSON の解釈に失敗し、そのアイテムだけ `error`。他のアイテムは続く。→ Task 3・Task 5 のテスト。
4. **応答の中の壊れた 1 行**（`log_date` が無い、`item_count` が 0 など）→ その行だけ飛ばして `skipped` に数え、残りは保存する。1 行のせいでそのアイテムが約 2 週間取れなくなる事態を避ける。→ Task 2・Task 5 のテスト。
5. **手動実行とスケジューラが同時に走る**→ 重複行は入らない（キーの一意制約）。ロック待ちは 30 秒。→ Task 4 のテスト。

---

## ファイル構成

```
rotracker/
  __init__.py
  __main__.py        # python3 -m rotracker → cli.main()
  config.py          # 設定の読み込み（Task 1）
  normalize.py       # 正規化とキー付け（Task 2）
  api.py             # HTTP 取得（Task 3）
  db.py              # SQLite・取りこぼしの判定（Task 4）
  fetch.py           # 取得の流れ（Task 5）
  cli.py             # コマンド・ログ（Task 1 で骨組み、Task 5・6 で拡張）
  report.py          # 表示データと HTML（Task 6）
  report_assets/
    aggregate.js     # 日別集計（ブラウザ・Node 両用）（Task 6）
    report.js        # 画面の描画（Task 6）
    report.css
tests/
  fixtures/          # 既存（実際の応答 2 件と none）
  test_config.py test_normalize.py test_api.py test_db.py test_fetch.py test_report.py
  js/aggregate.test.mjs
scripts/
  run-fetch.sh       # スケジューラから呼ぶ（Task 7）
  register-task.ps1  # タスク登録（Task 7）
config.yaml
README.md
```

テストの実行は、リポジトリ直下で `python3 -m unittest discover -s tests -v` を使う。

---

### Task 1: 骨組みと設定の読み込み

**Files:**
- Create: `rotracker/__init__.py`, `rotracker/__main__.py`, `rotracker/config.py`, `rotracker/cli.py`, `config.yaml`, `README.md`（見出しと実行方法の数行だけ。Task 7 で仕上げる）
- Test: `tests/test_config.py`, `tests/__init__.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class ItemConfig: id: int; memo: str | None = None`
  - `class ConfigError(Exception)`
  - `load_config(path: Path) -> list[ItemConfig]`
  - `cli.main(argv: list[str] | None = None) -> int`: サブコマンド `fetch`・`report` を argparse で受ける。この Task では、`fetch` は設定を読んで件数をログに出すだけにする。`ConfigError` なら標準エラーに `config error: <理由>` を出して 2 を返す。
  - `cli.setup_logging(log_dir: Path, today: str) -> None`: `log_dir/<today>.log` に追記する（INFO 以上）。標準エラーにも同じ内容を出す。
  - 共通オプション: `--config`（既定 `config.yaml`）、`--db`（既定 `data/market.db`）、`--out`（既定 `out/report.html`）、`--log-dir`（既定 `logs`）。パスはカレントディレクトリからの相対。

- [ ] **Step 1: 失敗するテストを書く** `tests/test_config.py`（一時ディレクトリに YAML を書いて読む）
  - `test_loads_items`: `items: [{id: 25865, memo: 時間の宝石}, {id: 470469}]` → `[ItemConfig(25865, "時間の宝石"), ItemConfig(470469, None)]`
  - `test_missing_file`: 存在しないパス → `ConfigError`。メッセージにパスを含む
  - `test_no_items`: `{}` と `items: []` → `ConfigError`
  - `test_id_must_be_int`: `id: "25865"`、`id: true`、`id: 0`、`id` なし → それぞれ `ConfigError`
  - `test_duplicate_id`: 同じ ID が 2 つ → `ConfigError`。メッセージに ID を含む
  - `test_cli_config_error_exit_2`: 壊れた設定で `main(["fetch", "--config", p, "--log-dir", tmp])` → 2
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_config -v` → ImportError で FAIL
- [ ] **Step 3: `config.py` と `cli.py`・`__main__.py` を実装する。** YAML は `yaml.safe_load`。`config.yaml` には spec の例（25865 と 470469）を書く
- [ ] **Step 4: 実行して通ることを確かめる** 同じコマンド → OK。`python3 -m rotracker fetch` もエラーなしで終わる
- [ ] **Step 5: コミット** `feat: project skeleton and config loading`

---

### Task 2: 正規化とキー付け

**Files:**
- Create: `rotracker/normalize.py`
- Test: `tests/test_normalize.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Trade`。フィールドは `item_id: int, item_name: str | None, world_id: int, world: str | None, log_date: str, price_total: int, item_count: int, unit_price: float, refining_level: int, grade_level: int, card_flag: int, card1..card4: str | None, rand_option1..rand_option5: str | None, attribute_stone: str | None, star_piece: str | None, mapname: str | None, make_flag: int`（spec「保存」の列と同じ名前・順）
  - `class BadTradeRow(ValueError)`
  - `parse_log_date(value: object) -> str | None`: `log_date` の値だけを解釈する。下の規則で `"YYYY-MM-DDTHH:MM:SS"` にし、解釈できなければ `None`。`normalize_trade` もこれを使う。取りこぼしの判定（Task 5）は、他の項目が壊れた行も含めて、応答の全行の `log_date` からこれで最古を求める
  - `normalize_trade(raw: dict, item_id: int) -> Trade`
  - `assign_trade_keys(trades: list[Trade]) -> list[tuple[str, Trade]]`: キーは `"<sha256 の16進>:<番号>"`

正規化の規則:
- 必須は `log_date`・`price`・`item_count`。無い、整数にできない、`item_count <= 0`、`price < 0` のどれかなら `BadTradeRow`。
- `log_date`: `"YYYY-MM-DD HH:MM:SS"` の後に `.fff` が付いていてもよい。`"YYYY-MM-DDTHH:MM:SS"` に変換する。合わなければ `BadTradeRow`。
- 整数の項目（`world_id`・`refining_level`・`GradeLevel`→`grade_level`・`card_flag`・`make_flag`）は、数値でも文字列でも `int` にする。無いか null なら 0。
- 任意の文字列の項目（`card1`〜`4`・`RandOption1`〜`5`・`attribute_stone`・`star_piece`）: `None`・`False`・`""` は `None`、文字列はそのまま、それ以外は `json.dumps(v, sort_keys=True, ensure_ascii=False)`。
- `unit_price = price_total / item_count`。
- キーのハッシュの入力は、spec の対象項目を次の順に並べたリストの `json.dumps(..., ensure_ascii=False, separators=(",", ":"))`: `item_id, world_id, log_date, price_total, item_count, refining_level, grade_level, card_flag, card1..4, rand_option1..5, attribute_stone, star_piece, make_flag`。

- [ ] **Step 1: 失敗するテストを書く** `tests/test_normalize.py`
  - `test_fixture_rows_normalize`: `tests/fixtures/item_25865.json` の全 1000 行が `BadTradeRow` を出さない。先頭行は `log_date == "2026-12-13T10:55:39"`、`price_total == 12600000`、`item_count == 20`、`unit_price == 630000.0`、`world == "Noatun"`
  - `test_card_names_kept`: `item_470469.json` に `card3 == "極限の魔力"` かつ `refining_level == 7` かつ `card_flag == 1` の行がある
  - `test_price_str_and_int_same_key`: 同じ行で `price` を `12600000` と `"12600000"` にした 2 つ → `assign_trade_keys` のキーが同じ
  - `test_display_names_not_in_key`: `item_name`・`world`・`mapname` だけを変えた 2 行 → キーが同じ
  - `test_identical_rows_numbered`: 同じ行が 3 つ → キーの末尾が `:0`・`:1`・`:2` で、ハッシュ部分は同じ
  - `test_bad_rows`: `log_date` なし、`item_count: "0"`、`price: "abc"`、`log_date: "2026/12/13"` → それぞれ `BadTradeRow`
  - `test_non_string_option`: `RandOption1: {"b": 1, "a": 2}` → `rand_option1 == '{"a": 2, "b": 1}'`
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_normalize -v` → FAIL
- [ ] **Step 3: `normalize.py` を実装する**
- [ ] **Step 4: 実行して通ることを確かめる** → OK
- [ ] **Step 5: コミット** `feat: normalize trades and assign dedup keys`

---

### Task 3: API 取得

**Files:**
- Create: `rotracker/api.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Produces:
  - `API_URL = "https://rotool.gungho.jp/item_trade_log_filtered_search/?item_id={item_id}&make_flag=0"`
  - `USER_AGENT = "ro-market-tracker/0.1"`
  - `class FetchError(Exception)`
  - `http_get(url: str, timeout: float = 30.0) -> bytes`: `urllib.request` で User-Agent を付けて GET する。200 以外は例外
  - `fetch_trades(item_id: int, get: Callable[[str], bytes] = http_get, sleep: Callable[[float], None] = time.sleep) -> list[dict]`
    - 応答が JSON の文字列 `"none"` なら `[]` を返す
    - `list` 以外の JSON、JSON でない応答、`get` の例外（`OSError`・`urllib.error.URLError`・`HTTPError`）は失敗とする
    - 失敗したら `sleep(5)` の後に 1 回だけやり直す。2 回とも失敗したら、最後の原因を文に含めて `FetchError` を出す

- [ ] **Step 1: 失敗するテストを書く** `tests/test_api.py`（`get` と `sleep` は偽物を渡す）
  - `test_returns_list`: `item_25865.json` の中身を返す `get` → 1000 件。`get` に渡った URL が、spec の「データ元」から書き起こした文字列 `"https://rotool.gungho.jp/item_trade_log_filtered_search/?item_id=25865&make_flag=0"` と一致する（`API_URL` を使って期待値を作らない）
  - `test_none_is_empty`: `none.json` → `[]`
  - `test_retry_then_success`: 1 回目に `URLError`、2 回目に正常 → リストが返る。`sleep` は `[5]` で 1 回だけ呼ばれる
  - `test_html_response_fails`: 2 回とも `b"<!DOCTYPE html>..."` → `FetchError`。`get` は 2 回呼ばれる
  - `test_non_list_json_fails`: `b'{"a":1}'` → `FetchError`
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_api -v` → FAIL
- [ ] **Step 3: `api.py` を実装する**
- [ ] **Step 4: 実行して通ることを確かめる** → OK
- [ ] **Step 5: コミット** `feat: API client with single retry`

---

### Task 4: SQLite の保存と取りこぼしの判定

**Files:**
- Create: `rotracker/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: `Trade`（Task 2）
- Produces:
  - `connect(path: Path) -> sqlite3.Connection`: 親ディレクトリを作る。`timeout=30`、`row_factory = sqlite3.Row`、`journal_mode=WAL`。スキーマは `CREATE TABLE IF NOT EXISTS`
  - `trades` テーブル: `Trade` の全フィールドと同じ名前の列に、`trade_key TEXT NOT NULL UNIQUE` と `first_seen_at TEXT NOT NULL` を加える。索引は `(item_id, log_date)`
  - `fetch_runs` テーブル: `id INTEGER PRIMARY KEY`、`run_started_at`、`item_id`、`status`（`ok`/`error`）、`received`、`inserted`、`skipped`、`gap`、`error`
  - `insert_trades(conn, keyed: list[tuple[str, Trade]], first_seen_at: str) -> int`: `INSERT OR IGNORE` で入れ、新しく入った件数を返す。1 トランザクションで行う
  - `latest_log_date(conn, item_id: int) -> str | None`
  - `@dataclass class RunRecord: run_started_at: str; item_id: int; status: str; received: int; inserted: int; skipped: int; gap: str; error: str | None`
  - `record_run(conn, run: RunRecord) -> None`
  - `FULL_RESPONSE_SIZE = 1000`、`GAP_NONE = "none"`、`GAP_POSSIBLE = "possible_gap"`、`GAP_AMBIGUOUS = "ambiguous_boundary"`
  - `check_gap(received: int, oldest_log_date: str | None, stored_latest: str | None) -> str`: `received != 1000` か `stored_latest is None` なら `none`。`oldest_log_date is None`（応答のどの行の `log_date` も解釈できない）なら、重なりを確かめられないので `possible_gap`。それ以外は、最古のほうが新しければ `possible_gap`、同じなら `ambiguous_boundary`、古ければ `none`

- [ ] **Step 1: 失敗するテストを書く** `tests/test_db.py`（一時ディレクトリの DB を使う）
  - `test_insert_twice_no_growth`: `item_25865.json` を正規化・キー付けして 2 回入れる → 1 回目は 1000、2 回目は 0。行数は 1000
  - `test_latest_log_date`: 上の後で `latest_log_date(conn, 25865) == "2026-12-13T10:55:39"`。他の ID は `None`
  - `test_check_gap_four_cases`: 1000 件で最古 `T12` と保存済み `T11` → `possible_gap`、同じ → `ambiguous_boundary`、最古 `T10` → `none`、保存済み `None` → `none`。999 件で最古が新しい → `none`。1000 件で最古 `None`・保存済み `T11` → `possible_gap`
  - `test_boundary_undercount_documented`: 同じ内容 3 件を入れ、次に同じ内容 4 件を入れる → 行数は 4（spec の「最大の件数」の挙動）
  - `test_concurrent_connections_no_duplicates`: 同じファイルに 2 つの `connect` で同じ `keyed` を入れる → 行数は 1000
  - `test_record_run_roundtrip`: `record_run` の後、`fetch_runs` に 1 行あり、値が一致する
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_db -v` → FAIL
- [ ] **Step 3: `db.py` を実装する**
- [ ] **Step 4: 実行して通ることを確かめる** → OK
- [ ] **Step 5: コミット** `feat: SQLite storage, run records and gap check`

---

### Task 5: 取得の流れと `fetch` コマンド

**Files:**
- Create: `rotracker/fetch.py`
- Modify: `rotracker/cli.py`（`fetch` を本実装にする）
- Test: `tests/test_fetch.py`

**Interfaces:**
- Consumes: `load_config`（1）、`normalize_trade`・`assign_trade_keys`・`BadTradeRow`（2）、`fetch_trades`・`FetchError`（3）、`connect`・`insert_trades`・`latest_log_date`・`check_gap`・`record_run`・`RunRecord`（4）
- Produces:
  - `now_jst() -> str`: `datetime.now(ZoneInfo("Asia/Tokyo"))` を `%Y-%m-%dT%H:%M:%S` にする
  - `fetch_item(conn, item: ItemConfig, run_started_at: str, get, sleep) -> RunRecord`: 次の順に処理する。取得 → 各行を正規化（`BadTradeRow` は飛ばして `skipped` に数え、WARNING ログ）→ `stored_latest = latest_log_date(...)` → `check_gap(len(raw), 応答の全行の log_date を parse_log_date で解釈した中の最古（正規化に失敗した行も含める）, stored_latest)` → キー付けと挿入 → 記録。`FetchError` なら `status="error"`、`error=str(e)`、件数は 0。`gap` が `none` 以外なら WARNING ログ
  - `run_fetch(conn, items: list[ItemConfig], get=http_get, sleep=time.sleep, interval: float = 2.0, now=now_jst) -> list[RunRecord]`: アイテムを順に処理する。2 件目以降は前に `sleep(interval)` を入れる。1 件の例外で止めない
  - `cli fetch`: 設定を読む → `run_fetch` → `report.write_report`（Task 6 で接続。この Task では呼ばない）。`run_fetch` と `write_report` の間は、将来の通知の「判定」を差し込む位置になる（spec「将来の通知」）。今回は何も置かないが、`run_fetch` の戻り値（`RunRecord` の一覧）をこの位置で受け取れる形にしておく。終了コードは、全件 `ok` なら 0、1 件でも `error` なら 1、設定エラーなら 2。各アイテムについて INFO で `item=<id> status=… received=… inserted=… skipped=… gap=…` を 1 行ずつ出す

- [ ] **Step 1: 失敗するテストを書く** `tests/test_fetch.py`（偽の `get` が URL の item_id に応じて fixture を返す。`sleep` は記録するだけ）
  - `test_two_items_ok`: 2 アイテム → 2 件の `RunRecord` が `ok`、`inserted == 1000`。`sleep` の呼び出しに `2.0` が 1 回含まれる
  - `test_second_run_inserts_nothing`: 同じ取得を 2 回 → 2 回目の `inserted == 0`、`gap == "none"`
  - `test_possible_gap_recorded`: DB に `log_date` が fixture の最古より前の取引を 1 件だけ入れておき、1000 件の fixture を取得 → `gap == "possible_gap"`。`fetch_runs` にも記録される
  - `test_gap_uses_raw_oldest_even_if_row_bad`: `item_25865.json` の最古の行（`log_date` は `2026-11-29 01:13:43.000`）の `price` を `"abc"` にして返す。DB には `log_date == "2026-11-29T01:13:43"` の取引を 1 件だけ入れておく → `gap == "ambiguous_boundary"`、`skipped == 1`（壊れた行の時刻も境界の判定に使う）
  - `test_bad_row_skipped`: fixture の 1 行の `log_date` を消して返す → `status == "ok"`、`skipped == 1`、`inserted == 999`
  - `test_network_down_all_items`: `get` が常に `URLError` → 全アイテムが `error` で記録され、処理は最後まで進む
  - `test_html_for_one_item_others_continue`: 1 つ目のアイテムだけ HTML を返す → 1 つ目は `error`、2 つ目は `ok`
  - `test_cli_exit_codes`: `get` を差し替えた `cli.main`（`cli` に `get` を注入する内部引数を用意してよい）で、全件成功 → 0、1 件エラー → 1
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_fetch -v` → FAIL
- [ ] **Step 3: `fetch.py` を実装し、`cli.py` の `fetch` をつなぐ**
- [ ] **Step 4: 実行して通ることを確かめる** `python3 -m unittest discover -s tests -v` → 全件 OK
- [ ] **Step 5: コミット** `feat: fetch pipeline and fetch command`

---

### Task 6: レポート（HTML）

**Files:**
- Create: `rotracker/report.py`, `rotracker/report_assets/aggregate.js`, `rotracker/report_assets/report.js`, `rotracker/report_assets/report.css`
- Modify: `rotracker/cli.py`（`report` コマンドを追加し、`fetch` の最後で `write_report` を呼ぶ）
- Test: `tests/test_report.py`, `tests/js/aggregate.test.mjs`

**Interfaces:**
- Consumes: `connect`（4）、`fetch_runs`・`trades` テーブル
- Produces:
  - `build_report_data(conn, generated_at: str) -> dict`。形は次のとおり:
    ```
    {"generated_at": str,
     "items": [{"item_id": int, "name": str,        # 最新の item_name。取引が無ければ "ID <id>"
                "trades": [[log_date, unit_price, item_count, refining_level, card_flag, grade_level], ...],  # log_date 昇順
                "last_success_at": str | None,       # status=ok の最新の run_started_at
                "last_status": "ok" | "error" | None,
                "problems": [{"at": str, "kind": "error" | "possible_gap" | "ambiguous_boundary", "detail": str}]}]}  # 直近 7 日、新しい順
    ```
    アイテムは、`trades` と `fetch_runs` に出てくる ID の和集合を、ID の昇順に並べる。
  - `render_report(data: dict) -> str`: 1 つの HTML を返す。`report.css` はインライン、`aggregate.js` と `report.js` はインラインの `<script>`、Chart.js は `https://cdn.jsdelivr.net/npm/chart.js@4` を読む。データは `<script id="data" type="application/json">` に `json.dumps(ensure_ascii=False)` で埋め込み、`</` を `<\/` に置換する
  - `write_report(conn, out_path: Path, generated_at: str) -> None`: 親ディレクトリを作る。一時ファイルに書いてから `os.replace` で置き換える（開いている最中に壊れた HTML を見せない）
  - `aggregate.js`: `export`（ESM）と、ブラウザ用の `window.ROAgg` の両方で公開する（例: 末尾で `if (typeof window !== "undefined") window.ROAgg = {...}`。Node は `.mjs` から import するため、render 時は `export` を取り除くか、Node 側で文字列を評価する。方式は実装者が選んでよい）
    - `filterTrades(trades, {days, refine: Set|null, card: Set|null, grade: Set|null}, nowIso) -> trades`: `days` が null なら全期間。期間は `nowIso` の日付から数えた直近 N 日
    - `dailyStats(trades) -> [{date: "YYYY-MM-DD", median, min, max, count}]`: 日付の昇順。`count` は取引の件数（個数の合計ではない）。`median` は単価の中央値で、件数が偶数なら中央 2 つの平均
  - 画面（`report.js`）: 先頭に生成時刻、各アイテムの最終成功時刻と問題の一覧（`possible_gap` は「欠落の可能性」、`ambiguous_boundary` は「境界があいまい」、`error` は「取得失敗」と表示）。期間のボタン（14日・30日・90日・全期間。既定は 30 日）。アイテムごとに精錬値・カード（なし/あり）・超越段階（なし/★1〜★4）のチェックボックス（未選択＝すべて）。グラフは、中央値の線、最低〜最高の帯、個々の取引の点（散布図）、下段に日別の件数の棒。条件に合う取引が無いときは「データなし」と表示する

- [ ] **Step 1: 失敗するテストを書く**
  - `tests/test_report.py`
    - `test_build_data_from_fixtures`: 2 つの fixture を入れた DB と `fetch_runs`（ok を 1 件、`possible_gap` を 1 件）→ アイテムは 2 つ、`trades` は各 1000 で昇順、`last_status == "ok"`、`problems` に `kind == "possible_gap"` が 1 件
    - `test_item_with_runs_but_no_trades`: `fetch_runs` だけがある ID → `name == "ID <id>"`、`trades == []`、例外を出さない
    - `test_problems_window_7_days`: 8 日前の error は `problems` に入らず、6 日前の error は入る
    - `test_render_escapes_script_close`: `item_name` に `</script>` を含む → 出力 HTML に `</script>` の生の並びがスクリプトの終わり以外に出ない（`<script id="data"` 以降、最初に出る `</script>` までが JSON として `json.loads` できる）
    - `test_write_report_atomic`: `write_report` の後にファイルがあり、同じディレクトリに一時ファイルが残っていない
    - `test_cli_report_and_fetch_writes_report`: `main(["report", ...])` → `out` にファイルができる。`fetch` の実行（偽の `get`）でも `out` が作られる。全件エラーでも作られる
  - `tests/js/aggregate.test.mjs`（`node:test`）
    - `dailyStats`: 同じ日の単価 `[1, 3, 2]` → median 2、min 1、max 3、count 3。`[1, 2, 3, 4]` → median 2.5。2 日分 → 日付の昇順
    - `filterTrades`: `days: 14` で 15 日前の取引が落ちる。`refine: new Set([7])` で精錬値 7 だけが残る。`card: new Set([1])` でカードありだけが残る。すべて null → 全件
- [ ] **Step 2: 実行して失敗を確かめる** `python3 -m unittest tests.test_report -v` と `node --test tests/js/aggregate.test.mjs` → FAIL
- [ ] **Step 3: `report.py` とアセットを実装し、`cli.py` に `report` を追加して `fetch` の最後から呼ぶ**
- [ ] **Step 4: 実行して通ることを確かめる** `python3 -m unittest discover -s tests -v` と `node --test tests/js/aggregate.test.mjs` → 全件 OK
- [ ] **Step 5: ブラウザで見た目を確かめる。** fixture の DB で `out/report.html` を作り、playwright-cli で開いてスクリーンショットを撮る。次を目で確かめる。2 つのグラフが描かれている。期間を切り替えると線が変わる。470469 で精錬値 7 にチェックを入れると点が減る。ブラウザのコンソールにエラーが出ていない
- [ ] **Step 6: コミット** `feat: HTML report with filters and status header`

---

### Task 7: 定期実行の仕組み、README、実地の確認

**Files:**
- Create: `scripts/run-fetch.sh`, `scripts/register-task.ps1`
- Modify: `README.md`

**Interfaces:**
- Consumes: `python3 -m rotracker fetch`（5・6）
- Produces:
  - `scripts/run-fetch.sh`: `set -eu`。スクリプトの親ディレクトリ（リポジトリ直下）に `cd` してから `exec /usr/bin/python3 -m rotracker fetch`。ツールのシェルは `.bashrc` を読まないので、絶対パスで呼ぶ。実行権限を付ける
  - `scripts/register-task.ps1`: 引数 `-Distro`（既定 `Ubuntu`）、`-RepoPath`（既定 `/home/rurute/workspaces/ro-market-tracker`）、`-IntervalHours`（既定 3）。`Register-ScheduledTask` で、タスク名 `RO market tracker` を登録する。内容は、`wsl.exe -d <Distro> -- <RepoPath>/scripts/run-fetch.sh` を、登録時刻から `IntervalHours` 時間ごとに無期限で繰り返す。`New-ScheduledTaskSettingsSet -StartWhenAvailable` を付ける。既にあれば `-Force` で置き換える。ログオン中のユーザーとして実行する（コンソールの窓が一瞬出る。README に書く）
  - `README.md`: 目的、必要なもの（WSL の Ubuntu、`python3`、`python3-yaml`）、`config.yaml` の書き方（アイテム ID は公式ツールの URL `/item/<ID>/0/` から取る）、コマンド（`fetch`・`report`・終了コード 0/1/2）、レポートの開き方（Windows から `\\wsl$\Ubuntu\home\rurute\workspaces\ro-market-tracker\out\report.html`）、定期実行の登録と解除（`Unregister-ScheduledTask -TaskName "RO market tracker"`）、ログと DB の場所、取りこぼしの判定の意味（spec の要約）、データは個人利用にとどめること

- [ ] **Step 1: 2 つのスクリプトを書く**
- [ ] **Step 2: 実地で 1 回取得する。** `scripts/run-fetch.sh` を WSL から直接実行する。終了コードが 0 であること、`data/market.db` の 2 アイテムに各 1000 件前後があること、`out/report.html` が作られること、`logs/<今日>.log` に 2 アイテム分の行があることを確かめる（公式サイトへの実際のアクセスは、この Step と Step 3 の 2 回の実行で、合計 4 リクエスト。リトライが起きれば最大 8。これ以外には実アクセスしない）
- [ ] **Step 3: もう 1 回実行する（実アクセスの 2 回目で最後）。** `inserted` が小さい値（新しく出た取引の数）で、`gap=none` であることをログで確かめる
- [ ] **Step 4: タスクの登録は自動で行わない。** Windows の設定を変えるので、ユーザーに確認を取ってから `powershell.exe -ExecutionPolicy Bypass -File scripts/register-task.ps1` を実行する。登録したら `Get-ScheduledTask -TaskName "RO market tracker" | Get-ScheduledTaskInfo` で次回の実行時刻を確かめる
- [ ] **Step 5: README を書く**
- [ ] **Step 6: コミット** `feat: scheduler scripts and README`

---

## レビューの記録

Codex（`codex exec`、read-only、ephemeral）による独立レビュー。要求源は承認済みの spec（承認時の HEAD c6f0287）。Codex 側に MCP サーバの設定はなく、どの回も起動ログは clean だった。run directory は `.ai/v01-run/` の下（git 管理外）。

| 回 | run directory | 対象 HEAD | 比較元 | verdict | 採用 |
|---|---|---|---|---|---|
| 1 | `20261213-120133-plan` | f5189bc | なし（新規の文書） | CHANGES_REQUESTED | 採用（0・A〜D を満たす） |
| 2 | `20261213-120405-plan` | ab0da92 | f5189bc | APPROVE | 採用（0・A〜D を満たす） |

- 直した D（1 回目）
  - F1: 取りこぼしの判定で、正規化できた行の最古を使っていた。spec は「応答の最古」を求めている。→ `parse_log_date` を追加し、応答の全行から最古を求めるようにした。どの行も解釈できないときの規則とテストも追加した（Task 2・4・5）。
  - F2: `node --test tests/js/` ではテストファイルを実行できない。→ ファイルを指定するようにした（Task 6）。
  - F3: URL のテストの期待値を、実装側の定数から作っていた。→ spec の文字列をそのまま書くようにした（Task 3）。
  - F4: 実アクセスの回数の記述が矛盾していた。→ 2 回の実行・計 4 リクエスト（リトライが起きれば最大 8）と明記した（Task 7）。
- S・H: なし。
- 残る限界: レビュアは PowerShell・タスクスケジューラ・ブラウザの表示・実際の API を確かめていない。
- APPROVE は、文書が要求源と整合しているというレビュアの判定である。実装済み・テスト成功・HUMAN の承認のどれでもない。
- HUMAN の工程承認: 「計画OK、Nativeで進めてください」（2026-12-13、承認時の HEAD b2af70c）
