# ローカルのサーバーと検索による追加 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `serve` コマンドで手元にダッシュボードと API を立て、画面の検索からアイテムを追加・外せるようにし、取得を「期限が来たアイテムだけ」「全体で同時に 1 つ」に変える。

**Architecture:** 追跡するアイテムを DB の `items` 表で持つ。取得の判断（期限・守り・停止・赤）は純粋な関数（`schedule.py`）にまとめ、取得の手順（順番札 → 印 → 問い合わせ → 保存）は `acquire.py` の 1 つの関数にして、`fetch`（毎時のタスク）とサーバー（`/open`・追加）が共用する。公式への問い合わせは DB の「順番札」（`slot.py`）を通し、プロセスとスレッドをまたいで逐次にする。画面は今の JS を API から読む形に変える。

**Tech Stack:** Python 3.12 標準ライブラリ（`http.server`・`sqlite3`・`urllib`・`threading`）、PyYAML（`config.yaml` の取り込みだけ）、ブラウザの JS（Chart.js は CDN）、テストは `unittest` と `node --test`、ブラウザの確認は playwright-cli。

**Spec:** `docs/superpowers/specs/2026-12-13-local-search-design.md`

## Global Constraints

- 新しい依存を足さない（標準ライブラリと既存の PyYAML だけ）。
- 公式への問い合わせ: リトライは 5 秒待って 1 回（今の `fetch_json_list`）、User-Agent は今のまま、前の応答の終わりから 2 秒空ける、全体で同時に 1 つまで。
- 時刻は今と同じ日本時間の ISO 文字列 `YYYY-MM-DDTHH:MM:SS`（`fetch.now_jst()`）。ただし順番札と取得中の印の期限は、`time.time()` の秒（REAL）で持つ。
- 数値: 守り 2 時間 45 分／期限の余裕 15 分／間隔 3〜24 時間／目標 300 件／停止 60 日／`job_stale` 2 時間／`overdue` の猶予 6 時間／検索の控え 7 日／3 時間ごとの登録の疑い 2.5 時間／札の期限 90 秒・延長 30 秒ごと／札の待ち 画面 60 秒・`fetch` 5 分／取得前の `/open` の取り直しも 2 時間 45 分。
- サーバーは `127.0.0.1` で待ち受け、既定のポートは 8765。
- 画面の文言は spec のとおり（「追跡中」「停止中」「＋追加」「7 日以内に検索済み（公式には問い合わせていません）」「見つかりません」「検索に失敗しました。少し待ってからもう一度」「更新中…」「別の取得の途中です」「混み合っています。少し待ってからもう一度」「追跡をやめますか？ データは残り、もう一度検索して追加すれば履歴ごと戻ります」「停止中（M/D から）・開くと再開」「停止中・タイルを押すと再開」「このアイテムは外されています。検索から追加してください」「検索から追加してください」「検索から追加するか、停止中のタイルを押して再開してください」「まだ取得していません」「定期実行が止まっていないか確認してください」「定期実行が 3 時間ごとのままかもしれません。scripts/register-task.ps1 を実行し直してください」）。
- テストは公式に接続しない（`tests/fixtures/` と差し替えた HTTP・時計・待ち）。

## Review Focus

1. **Windows のブラウザから WSL の `127.0.0.1:8765` に届かない**（WSL2 の localhost 転送が無効な環境）→ 届かないときに何をすればよいかが分かること。Task 11 の手動確認と README に、届かないときの確認点（`.wslconfig` の `localhostForwarding`）を書く。
2. **検索の語句に記号や半角・全角が混ざる**（`&`・`%`・`?`・半角カナ・前後の全角空白）→ 正しく URL エンコードされ、NFKC で同じ語句として控えが効くこと。Task 7 にテストを足す。
3. **公式の検索が該当なしで `"none"` を返す** → 候補 0 件で「見つかりません」になり、エラーにならないこと（控えにも 0 件として残る）。Task 7 にテストを足す。
4. **`fetch` とサーバーが同時に DB に書く**（`database is locked`）→ 待って続行し、どちらも失敗しないこと。札と印の書き込みは `BEGIN IMMEDIATE` で、接続の `timeout=30` を使う。Task 4 に 2 つの接続から同時に札を取るテストを足す。
5. **サーバーが取得の途中で落ちる**（Ctrl+C、WSL の停止）→ 札と印が 90 秒で解け、次の `fetch` が取得を続けられること。Task 4・Task 5 に期限切れのテストを足す。

---

## File Structure

| ファイル | 役割 |
|---|---|
| `rotracker/db.py`（変更） | 新しい表（`items`・`search_cache`・`job_runs`・`request_slot`）と `fetch_runs.source` 列、`RunRecord.source` |
| `rotracker/schedule.py`（新規） | 期限・守り・間隔・停止・`overdue`・赤・`job_stale`・3 時間ごとの疑い。純粋な関数だけ |
| `rotracker/items.py`（新規） | `items` 表の操作（取り込み・追加・開く・外す・停止・一覧・期限の来たもの） |
| `rotracker/slot.py`（新規） | 順番札（取得・延長・返却） |
| `rotracker/acquire.py`（新規） | 1 アイテムの取得の手順（spec §7 の手順 0〜4）と、取得後の `items` の更新 |
| `rotracker/fetch.py`（変更） | 取得と保存の中身（`fetch_and_store`）と、毎時の仕事（`run_job`） |
| `rotracker/cards.py`（変更） | 問い合わせを外から渡す関門（`gate`）で順番札を通す |
| `rotracker/search.py`（新規） | 名前検索（正規化・控え・`make_flag` 0・状態の付与） |
| `rotracker/dashboard.py`（新規、`report.py` を置き換え） | `/api/dashboard` と 1 アイテム分のデータ |
| `rotracker/server.py`（新規） | `ThreadingHTTPServer`、ルーティング、`Host` と `X-RO-Tracker` の確認、静的ファイル |
| `rotracker/cli.py`（変更） | `fetch` の書き直し、`serve` の追加、`report` の削除 |
| `rotracker/report_assets/index.html`（新規） | 画面の骨組み |
| `rotracker/report_assets/report.js`・`report.css`・`aggregate.js`（変更） | API から読む、検索、「⋯」メニュー、停止中、更新中、自動の選択 |
| `rotracker/report.py`（削除）、`tests/test_report.py`（削除し `tests/test_dashboard.py` に移す） | |
| `scripts/register-task.ps1`（変更）、`scripts/open-dashboard.ps1`（新規）、`README.md`（変更） | |
| `tests/browser/serve_fixture.py`（新規） | ブラウザの確認用に、fixture の DB と偽の公式でサーバーを立てる |

---

### Task 1: DB の表を足す

**Files:**
- Modify: `rotracker/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces:
  - `RunRecord` の最後に `source: str = "job"` を足す（`"job"` か `"screen"`）。`record_run(conn, run)` は `source` も書く。
  - `connect(path)` が作る表:
    ```sql
    CREATE TABLE IF NOT EXISTS items (
      item_id INTEGER PRIMARY KEY, name TEXT, status TEXT NOT NULL,
      added_at TEXT NOT NULL, last_viewed_at TEXT, paused_at TEXT, removed_at TEXT, resumed_at TEXT,
      last_attempt_at TEXT, last_attempt_ok INTEGER, last_success_at TEXT, interval_hours REAL,
      next_due_at TEXT, fetching_until REAL, fetching_holder TEXT, rate_per_hour REAL);
    CREATE TABLE IF NOT EXISTS search_cache (query TEXT PRIMARY KEY, results TEXT NOT NULL, searched_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS job_runs (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, card_priced INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS request_slot (id INTEGER PRIMARY KEY CHECK (id = 1), holder TEXT, expires_at REAL, next_allowed_at REAL);
    ```
    `request_slot` には `(1, NULL, NULL, 0)` の行を 1 つ入れておく（`INSERT OR IGNORE`）。
  - `fetch_runs` に `source TEXT NOT NULL DEFAULT 'job'` を、今の `_migrate` と同じ流儀（`PRAGMA table_info` で無ければ `ALTER TABLE`）で足す。今ある行は `job` になる。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_new_tables_and_slot_row(self):
    conn = connect(self.tmp / "m.db")
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    self.assertTrue({"items", "search_cache", "job_runs", "request_slot"} <= names)
    self.assertEqual([tuple(r) for r in conn.execute("SELECT id, holder, next_allowed_at FROM request_slot")], [(1, None, 0)])  # rows are sqlite3.Row

def test_fetch_runs_source_added_to_old_db(self):
    # make an old-shape fetch_runs (without source) with one row, then connect()
    ...
    self.assertEqual(conn.execute("SELECT source FROM fetch_runs").fetchone()[0], "job")

def test_record_run_writes_source(self):
    record_run(conn, RunRecord("2026-12-13T12:00:00", 1, "ok", 1, 1, 0, "none", None, "screen"))
    self.assertEqual(conn.execute("SELECT source FROM fetch_runs").fetchone()[0], "screen")

def test_connect_twice_keeps_one_slot_row(self): ...  # count(*) == 1
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_db -v` / Expected: 上の 4 件が FAIL。
- [ ] **Step 3: `db.py` に表・列・`RunRecord.source` を足す**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v` / Expected: 全件 PASS（既存のテストも）。
- [ ] **Step 5: Commit** — `git add rotracker/db.py tests/test_db.py && git commit -m "feat: items, search cache, job runs and request slot tables"`

---

### Task 2: 判断の関数（`schedule.py`）

**Files:**
- Create: `rotracker/schedule.py`
- Test: `tests/test_schedule.py`

**Interfaces:**
- Produces（引数の時刻は ISO 文字列、`None` 可のものは明記）:
  - 定数 `GUARD = timedelta(hours=2, minutes=45)`、`DUE_SLACK = timedelta(minutes=15)`、`MIN_INTERVAL_H = 3`、`MAX_INTERVAL_H = 24`、`TARGET_NEW_TRADES = 300`、`PAUSE_AFTER = timedelta(days=60)`、`JOB_STALE_H = 2`、`OVERDUE_GRACE_H = 6`、`SEARCH_TTL = timedelta(days=7)`、`THREE_HOUR_GAP_H = 2.5`
  - `add_hours(iso: str, hours: float) -> str`
  - `guard_allows(last_attempt_at: str | None, now: str) -> bool` — `None` なら True、`now - last >= GUARD` なら True。
  - `is_due(next_due_at: str | None, run_start: str) -> bool` — `None` なら True、`next_due_at <= run_start + DUE_SLACK` なら True。
  - `next_interval_hours(inserted: int, since: str | None, attempt_at: str, gap: str) -> float` — `gap != "none"` か `since is None` か、経過時間（`attempt_at - since`）が 0 以下なら 3。速さ＝`inserted / 経過時間`、0 なら 24。`300 / 速さ` を 3〜24 に収める。
  - `should_pause(last_viewed_at: str | None, now: str) -> bool` — `now - last_viewed_at >= PAUSE_AFTER`（`None` は False）。
  - `item_overdue(last_success_at, interval_hours, added_at, resumed_at, now) -> bool` — 成功が無ければ `max(added_at, resumed_at) + 6h`、あれば `max(last_success_at, resumed_at) + (interval_hours or 3) + 6h` を過ぎたら True。
  - `item_alert(status, last_attempt_ok, last_attempt_at, resumed_at, overdue) -> bool` — `status == "active"` かつ（`overdue` または（`last_attempt_ok == 0` かつ（`resumed_at is None` または `last_attempt_at >= resumed_at`）））。
  - `job_stale(job_last_run_at: str | None, now: str) -> bool` — `None` は False、2 時間を超えたら True。
  - `three_hour_schedule_suspected(job_starts_desc: list[str]) -> bool` — 新しい順の直近 3 件の間の 2 つの間隔が、どちらも 2.5 時間以上なら True（3 件未満は False）。

- [ ] **Step 1: 失敗するテストを書く**（どれも境目を両側から確かめる）

```python
T = "2026-12-13T12:00:00"
def test_guard(self):
    self.assertTrue(guard_allows(None, T))
    self.assertFalse(guard_allows("2026-12-13T09:15:01", T))
    self.assertTrue(guard_allows("2026-12-13T09:15:00", T))
def test_is_due_uses_15_min_slack(self):
    self.assertTrue(is_due("2026-12-13T12:15:00", T))
    self.assertFalse(is_due("2026-12-13T12:15:01", T))
    self.assertTrue(is_due(None, T))
def test_next_interval(self):
    self.assertEqual(next_interval_hours(100, "2026-12-13T09:00:00", T, "none"), 9)   # 100/3h -> 300 in 9h
    self.assertEqual(next_interval_hours(1000, "2026-12-13T09:00:00", T, "none"), 3)  # clamp low
    self.assertEqual(next_interval_hours(0, "2026-12-12T12:00:00", T, "none"), 24)
    self.assertEqual(next_interval_hours(5, "2026-12-12T12:00:00", T, "possible_gap"), 3)
    self.assertEqual(next_interval_hours(5, None, T, "none"), 3)
    self.assertEqual(next_interval_hours(5, T, T, "none"), 3)   # resumed in the same second
def test_should_pause_at_60_days(self):
    self.assertTrue(should_pause("2026-10-14T12:00:00", T))
    self.assertFalse(should_pause("2026-10-14T12:00:01", T))
def test_overdue(self):
    # success 2026-12-13T00:00 + 9h + 6h = 15:00
    self.assertFalse(item_overdue("2026-12-13T00:00:00", 9, "2026-12-01T00:00:00", None, "2026-12-13T15:00:00"))
    self.assertTrue(item_overdue("2026-12-13T00:00:00", 9, "2026-12-01T00:00:00", None, "2026-12-13T15:00:01"))
    # never succeeded: added + 6h
    self.assertFalse(item_overdue(None, None, "2026-12-13T06:00:00", None, T))
    # resumed after an old success: base is resumed_at
    self.assertFalse(item_overdue("2026-09-01T00:00:00", 3, "2026-08-01T00:00:00", "2026-12-13T10:00:00", T))
def test_alert(self):
    self.assertFalse(item_alert("paused", 0, T, None, True))
    self.assertTrue(item_alert("active", 0, T, None, False))
    self.assertFalse(item_alert("active", 0, "2026-09-01T00:00:00", "2026-12-13T10:00:00", False))  # failure before resume
    self.assertTrue(item_alert("active", 1, T, None, True))
def test_job_stale(self):
    self.assertFalse(job_stale(None, T))
    self.assertFalse(job_stale("2026-12-13T10:00:00", T))
    self.assertTrue(job_stale("2026-12-13T09:59:59", T))
def test_three_hour_schedule(self):
    self.assertTrue(three_hour_schedule_suspected(["2026-12-13T12:00:00", "2026-12-13T09:00:00", "2026-12-13T06:00:00"]))
    self.assertFalse(three_hour_schedule_suspected(["2026-12-13T12:00:00", "2026-12-13T11:00:00", "2026-12-13T08:00:00"]))
    self.assertFalse(three_hour_schedule_suspected(["2026-12-13T12:00:00", "2026-12-13T09:00:00"]))
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_schedule -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: `rotracker/schedule.py` を実装する**（`datetime.fromisoformat` で比べる）
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest tests.test_schedule -v` / Expected: PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: scheduling rules as pure functions"`

---

### Task 3: アイテムの状態（`items.py`）

**Files:**
- Create: `rotracker/items.py`
- Test: `tests/test_items.py`

**Interfaces:**
- Consumes: `schedule.should_pause`、`schedule.is_due`、`config.load_config`・`ConfigError`
- Produces:
  - `class ItemNotFound(Exception)`、`class ItemRemoved(Exception)`
  - `get_item(conn, item_id: int) -> sqlite3.Row | None`
  - `import_config_if_empty(conn, config_path: Path, now: str) -> int` — `items` が空で `config_path` があれば、設定の順に `added_at` を `now` から 1 秒ずつずらして入れ（順を保つため）、`status='active'`、`last_viewed_at=now`、`interval_hours=3`、`next_due_at=now`、`name=NULL`（memo は自分用のメモなので名前に使わない。名前は取引の `item_name` から出る）。`last_attempt_at`・`last_attempt_ok` は `fetch_runs` のそのアイテムの最後の記録（`ok` なら 1）、`last_success_at` は最後の `ok` の記録。入れた件数を返す。`items` が空でない、またはファイルが無ければ 0。壊れていれば `ConfigError` をそのまま投げる。
  - `add_item(conn, item_id: int, name: str | None, now: str) -> str` — 前の状態（`"new"`・`"active"`・`"paused"`・`"removed"`）を返す。どの場合も `last_viewed_at=now`。`new`: 入れる（`added_at=now`）。`removed`: `active`、`added_at=now`、`resumed_at=now`、`removed_at=NULL`。`paused`: `active`、`resumed_at=now`、`paused_at=NULL`。`active`: 状態と `added_at` は変えない。`name` が与えられれば更新。
  - `open_item(conn, item_id: int, now: str) -> str` — 前の状態を返す。無ければ `ItemNotFound`、`removed` なら `ItemRemoved`（何も変えない）。`paused` なら `active`・`resumed_at=now`・`paused_at=NULL`。`last_viewed_at=now`。
  - `remove_item(conn, item_id: int, now: str) -> None` — 無ければ `ItemNotFound`。`removed` なら何もしない。それ以外は `status='removed'`・`removed_at=now`。
  - `pause_stale(conn, now: str) -> list[int]` — `active` で `should_pause` のものを `paused`・`paused_at=now` にし、その ID を返す。
  - `list_items(conn) -> list[sqlite3.Row]` — `active` と `paused` を `added_at, item_id` の順で。
  - `due_items(conn, run_start: str) -> list[int]` — `active` で `is_due(next_due_at, run_start)` のもの、`added_at` の順。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_import_keeps_order_and_fills_from_fetch_runs(self):
    record_run(conn, RunRecord("2026-12-13T09:00:00", 480188, "ok", 1000, 5, 0, "none", None))
    record_run(conn, RunRecord("2026-12-13T12:00:00", 480188, "error", 0, 0, 0, "none", "x"))
    n = import_config_if_empty(conn, cfg_with([27324, 480188, 470390]), NOW)
    self.assertEqual(n, 3)
    self.assertEqual([r["item_id"] for r in list_items(conn)], [27324, 480188, 470390])
    r = get_item(conn, 480188)
    self.assertEqual((r["last_attempt_at"], r["last_attempt_ok"], r["last_success_at"], r["interval_hours"], r["next_due_at"], r["last_viewed_at"]),
                     ("2026-12-13T12:00:00", 0, "2026-12-13T09:00:00", 3, NOW, NOW))
def test_import_only_once(self): ...            # second call returns 0
def test_import_broken_config_raises(self): ... # ConfigError, items stays empty
def test_add_new_and_readd_removed_goes_last(self):
    add_item(conn, 1, "a", T1); add_item(conn, 2, "b", T2); remove_item(conn, 1, T3)
    self.assertEqual(add_item(conn, 1, "a", T4), "removed")
    self.assertEqual([r["item_id"] for r in list_items(conn)], [2, 1])
    r = get_item(conn, 1); self.assertEqual((r["status"], r["resumed_at"], r["last_viewed_at"]), ("active", T4, T4))
def test_add_active_or_paused_keeps_order(self): ...  # added_at unchanged; paused -> active with resumed_at
def test_open(self):
    with self.assertRaises(ItemNotFound): open_item(conn, 99, T1)
    remove_item(conn, 1, T2)
    with self.assertRaises(ItemRemoved): open_item(conn, 1, T3)
    # paused -> active, resumed_at, last_viewed_at
def test_remove_idempotent_and_unknown(self): ...
def test_pause_stale_after_60_days(self): ...   # 60 days exactly -> paused, a second less -> active
def test_due_items(self): ...                    # next_due_at None and <= start+15min are due; paused never due
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_items -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: `rotracker/items.py` を実装する**（書き込みは `with conn:` で 1 トランザクション）
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest tests.test_items -v` / Expected: PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: item list with add, open, remove, auto-pause and config import"`

---

### Task 4: 順番札（`slot.py`）

**Files:**
- Create: `rotracker/slot.py`
- Test: `tests/test_slot.py`

**Interfaces:**
- Produces:
  - `class RequestSlot` — `__init__(self, db_path: Path, holder: str, *, clock=time.time, sleep=time.sleep, lease: float = 90.0, renew_every: float = 30.0, gap: float = 2.0, poll: float = 0.2)`
    - `acquire(self, wait_max: float) -> bool` — `BEGIN IMMEDIATE` で `request_slot` を見て、`holder` が空か `expires_at < clock()`、かつ `next_allowed_at <= clock()` なら、`holder=self.holder`・`expires_at=clock()+lease` にして True。そうでなければ `poll` 秒待って繰り返し、`wait_max` を超えたら False。取ったら延長のスレッドを始める。
    - `release(self, sent: bool) -> None` — 延長のスレッドを止め、`holder` が自分なら `holder=NULL`・`expires_at=NULL` にし、`sent` が True のときだけ `next_allowed_at=clock()+gap`。
    - 延長: `renew_every` 秒ごとに、自分の接続で `request_slot.expires_at` と `items.fetching_until`（`fetching_holder=self.holder` の行）を `clock()+lease` にする。
    - `expires_at(self) -> float` — 印に入れる期限（今の札の期限）を返す。
  - `class SlotBusy(FetchError)` — 札を待ちきれなかったことを表す（`FetchError` の子なので、カードでは今と同じく `fetch_failed` になる）。
  - `run_with_slot(slot: RequestSlot, wait_max: float, fn: Callable[..., T], *args) -> T` — 取れなければ `SlotBusy`。取れたら `fn(*args)` を呼び、成否にかかわらず `release(sent=True)`。カードの関門と検索で使う。
  - 札の持ち主の名前は `f"{os.getpid()}-{threading.get_ident()}-{uuid4().hex[:6]}"`（Task 5 以降で作る側が渡す）。

- [ ] **Step 1: 失敗するテストを書く**（実時間を使い、`lease=0.3`・`renew_every=0.1`・`gap=0.05`・`poll=0.01` で速くする）

```python
def test_two_threads_never_overlap_and_keep_gap(self):
    # two threads, each acquire -> record (start,end) of a fake 0.05s request -> release(sent=True), 5 times
    # assert intervals do not overlap and next start >= previous end + 0.05
def test_two_connections_concurrently(self): ...     # Review Focus 4: two RequestSlot on same db file, no "database is locked" error
def test_wait_max_gives_up(self):
    a.acquire(1); self.assertFalse(b.acquire(0.05))
def test_release_without_send_keeps_next_allowed(self): ...  # release(sent=False) -> other acquires immediately
def test_lease_renewed_while_held(self):
    a.acquire(1); time.sleep(0.6)                    # longer than lease
    self.assertFalse(b.acquire(0.05))                # still held thanks to renewal
def test_expired_slot_taken_after_crash(self):       # Review Focus 5
    a.acquire(1); a._stop_renewal_for_test()         # simulate a dead process
    time.sleep(0.35); self.assertTrue(b.acquire(0.1))
def test_renewal_extends_item_lock(self): ...        # items.fetching_until for fetching_holder == holder moves forward
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_slot -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: `rotracker/slot.py` を実装する**（延長は `threading.Thread(daemon=True)` と `threading.Event`。延長のスレッドは自分の `sqlite3.connect(db_path, timeout=30)` を使う。テスト用に延長を止める内部メソッドを持ってよい）
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest tests.test_slot -v` / Expected: PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: cross-process request slot with lease renewal"`

---

### Task 5: 1 アイテムの取得の手順（`acquire.py`、`fetch.fetch_and_store`）

**Files:**
- Create: `rotracker/acquire.py`
- Modify: `rotracker/fetch.py`（`fetch_item` を `fetch_and_store` に置き換え）
- Test: `tests/test_acquire.py`、`tests/helpers.py`（新規。`tests/test_fetch.py` の `FixtureGet`・`fixture_rows`・`seed_trade` を移し、`tests/test_fetch.py` と `tests/test_report.py` はここから import するように直す）

**Interfaces:**
- Consumes: `RequestSlot`、`schedule.guard_allows`・`next_interval_hours`・`add_hours`、`RunRecord(source)`
- Produces:
  - `fetch.fetch_and_store(conn, item_id: int, run_started_at: str, source: str, get, sleep) -> RunRecord` — 今の `fetch_item` の中身（取得・正規化・取りこぼしの判定・保存・記録）をそのまま使い、`ItemConfig` の代わりに `item_id` を受け、`RunRecord.source` を書く。
  - `@dataclass AttemptOutcome: fetched: bool; run: RunRecord | None; note: str | None` — `note` は `None`・`"busy"`（別の取得の途中）・`"crowded"`（混み合っています）・`"recent"`（守りにかかった。画面には何も添えない）。
  - `attempt_item(conn, db_path: Path, item_id: int, *, source: str, attempt_time: str | None, now: Callable[[], str], wait_max: float, get, sleep, clock=time.time, slot_kwargs: dict | None = None) -> AttemptOutcome`
    - 手順 0（`source == "screen"` のときだけ）: `guard_allows(last_attempt_at, now())` が False なら札を取らずに `AttemptOutcome(False, None, "recent")`。
    - 手順 1: `RequestSlot(db_path, holder, **slot_kwargs).acquire(wait_max)`。False なら `("crowded")`（何も書かない）。取れたら、ここから手順 4 までを `try/finally` で囲み、どこで例外が出ても札を必ず返す（送る前なら `release(sent=False)`、送った後なら `release(sent=True)`）。
    - 手順 2: `BEGIN IMMEDIATE` で読み直す。`fetching_holder` があり `fetching_until > clock()` なら `release(sent=False)` して `"busy"`。守りの「今」（`attempt_time` か、無ければ `now()`）で `guard_allows` が False なら `release(sent=False)` して `"recent"`。それ以外は `fetching_holder=holder`・`fetching_until=slot.expires_at()`・`last_attempt_at=<その今>` を書く。
    - 手順 3: `fetch_and_store(conn, item_id, <その今>, source, get, sleep)`。
    - 想定外の例外（手順 3・4 の中で `FetchError` 以外が起きたとき）: `attempt_item` の中で捕まえる。`fetch_and_store` がまだ記録していなければ `RunRecord(<その今>, item_id, "error", 0, 0, 0, "none", f"unexpected: {e}", source)` を記録し、`items` に `last_attempt_ok=0`・`next_due_at=add_hours(<その今>, 3)` を書く。`fetch_and_store` がすでに記録していれば（手順 4 の更新で例外が出た場合）、二重に記録せず、`last_attempt_ok` をその記録の成否に合わせ、`next_due_at=add_hours(<その今>, 3)` だけを書く（記録と `items` の食い違いを作らない）。そのうえで`log.exception` して、`AttemptOutcome(True, その記録, None)` を返す（例外は外に出さない）。こうすると赤の判定（`last_attempt_ok`）にもそのまま出て、`fetch` でも画面でも同じ扱いになる。
    - 手順 4: `items` を更新する（`status` は書かない。途中で外されても `removed` のまま）: `last_attempt_ok`。**成功のときだけ** `last_success_at`、`interval_hours = next_interval_hours(run.inserted, since, <その今>, run.gap)`、`next_due_at = add_hours(<その今>, interval)`、`rate_per_hour` を書く。`since` は `resumed_at` が前回の成功より新しければ `resumed_at`、そうでなければ前回の成功。失敗なら `next_due_at = add_hours(<その今>, 3)`。`fetching_holder`・`fetching_until` を NULL に。最後に `release(sent=True)`（例外でも必ず）。

- [ ] **Step 1: 失敗するテストを書く**（`FixtureGet` は `tests/test_fetch.py` のものを `tests/helpers.py` に移して共用する。時計は差し替え）

```python
def test_screen_recent_attempt_returns_without_slot(self):  # guard -> "recent", no HTTP call, slot never taken
def test_job_uses_given_attempt_time(self):
    out = attempt_item(..., source="job", attempt_time="2026-12-13T12:00:00", now=lambda: "2026-12-13T12:07:00", ...)
    r = get_item(conn, 25865)
    self.assertEqual(r["last_attempt_at"], "2026-12-13T12:00:00")
    self.assertEqual(tuple(conn.execute("SELECT run_started_at, source FROM fetch_runs").fetchone()), ("2026-12-13T12:00:00", "job"))
def test_screen_records_send_time_and_source(self): ...
def test_success_sets_interval_and_due(self): ...    # first success -> 3h; second with 100 new over 3h -> 9h
def test_failure_sets_due_3h_later_and_keeps_interval(self): ...  # interval_hours and last_success_at unchanged after a failure
def test_gap_sets_3h(self): ...
def test_rate_measured_from_resumed_at(self): ...    # old success 60 days ago, resumed 3h ago, 100 new -> 9h, not 24h
def test_slot_timeout_is_not_an_attempt(self):       # another holder keeps the slot; wait_max 0.05 -> "crowded", last_attempt_at unchanged, fetching_holder NULL
def test_busy_when_lock_held(self): ...              # fetching_holder set with future fetching_until -> "busy", no HTTP
def test_recheck_guard_after_waiting(self): ...      # last_attempt_at written by "another" path before step 2 -> "recent", next_allowed_at unchanged
def test_remove_during_fetch_keeps_removed(self):    # get() calls remove_item() on a second connection, then returns fixture
    self.assertEqual(get_item(conn, 25865)["status"], "removed")
def test_unexpected_exception_recorded_once(self): ...  # get raises RuntimeError -> one fetch_runs error row 'unexpected: ...', last_attempt_ok 0, next_due +3h, fetching_holder NULL, slot released, schedule.item_alert(...) on the stored row is True
def test_guard_holds_across_paths(self):              # spec test: after success and after failure, repeated screen attempts and hourly job attempts within 2h45m make no HTTP call; at exactly 2h45m a screen attempt fetches
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_acquire -v` / Expected: FAIL。
- [ ] **Step 3: `fetch_and_store` と `attempt_item` を実装する**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v` / Expected: PASS（`tests/test_fetch.py` の `run_fetch` のテストは Task 6 で書き換えるので、この時点では `fetch_item` を呼ぶテストを `fetch_and_store` に合わせて直す）。
- [ ] **Step 5: Commit** — `git commit -m "feat: single acquisition path shared by job and screen"`

---

### Task 6: 毎時の仕事（`fetch` コマンド）とカードの関門

**Files:**
- Modify: `rotracker/fetch.py`（`run_fetch` を `run_job` に置き換え）、`rotracker/cards.py`、`rotracker/cli.py`、`scripts/register-task.ps1`
- Test: `tests/test_fetch.py`、`tests/test_cards.py`、`tests/test_config.py`

**Interfaces:**
- Consumes: `items.import_config_if_empty`・`pause_stale`・`due_items`、`acquire.attempt_item`、`slot.run_with_slot`・`RequestSlot`
- Produces:
  - `cards.price_pending_cards(conn, now, get=http_get, sleep=time.sleep, interval=2.0, gate=None)` — `gate` が与えられたら、各問い合わせを `sleep(interval); fn(*args)` の代わりに `gate(fn, *args)` で行う（`None` なら今のまま）。関門が `FetchError` を投げたら、今と同じく `fetch_failed` になる。
  - `@dataclass JobResult: runs: list[RunRecord]; skipped: list[int]; paused: list[int]; card_counts: dict | None`
  - `fetch.run_job(conn, db_path: Path, run_start: str, *, get, sleep, now, clock=time.time, slot_kwargs=None, job_wait: float = 300.0) -> JobResult`
    1. `job_runs` に `started_at=run_start` を入れる。
    2. `pause_stale(conn, run_start)`。
    3. `due_items(conn, run_start)` を順に `attempt_item(source="job", attempt_time=run_start, wait_max=job_wait, ...)`。`fetched` なら `runs` に、そうでなければ `skipped` に入れ、`log.info("item=%d skipped (%s)", id, note)`。
    3b. 想定外の例外は `attempt_item` が記録して `fetched=True` の失敗として返すので、`runs` に入り、次のアイテムへ進む（ユーザーの決定: 今の動きを保つ）。手順 2 より前（DB の読み書きなど）で `attempt_item` 自体が例外を出したときだけ、`run_job` が `log.exception` して `RunRecord(run_start, item_id, "error", 0, 0, 0, "none", f"unexpected: {e}", "job")` を記録し、次へ進む。
    4.（この手順全体を `run_job` の中で `try/except Exception` で包み、失敗しても `runs` と終了コードに影響させない。ログは下の cli の項のとおり。`card_counts` に結果を入れ、失敗なら `None`）`job_runs` の `card_priced=1` の最新の `started_at` が無いか、`guard_allows(それ, run_start)` なら、`price_pending_cards(conn, run_start, get, sleep, gate=lambda fn, *a: run_with_slot(RequestSlot(db_path, holder, **(slot_kwargs or {})), job_wait, fn, *a))` を呼び、今回の `job_runs` の行を `card_priced=1` にする。
  - `cli`: `fetch` は、最初に `now()` を **1 回だけ**呼んで `run_start` とし、それを取り込みと `run_job` の両方に使う（今の `test_cli_card_price_uses_fetch_start_time` は 2 回目以降に別の時刻を返すため）。`import_config_if_empty`（`ConfigError` は今と同じログを出して 2）→ `run_job` → 終了コード（`runs` に `status != "ok"` があれば 1、なければ 0）。レポートは書かない。`report` サブコマンドは消す（`serve` は Task 9）。
  - カードの相場調べ（手順 4）は、今の `cli._price_cards` と同じく `try/except` で包み、失敗しても終了コードに影響させず、`cards: checked=… searches=… lookups=… ok=… not_found=… no_trades=… fetch_failed=… invalid=…` の 1 行をログに出す（引き継ぎ元の spec の決まり）。今の `test_cli_card_lookup_failure_does_not_change_exit` と `test_cli_logs_card_counts` は残して通す。
  - `main(argv, *, _get=None, _sleep=None, _now=None, _slot_kwargs=None)` — `_slot_kwargs` を `run_job` の `slot_kwargs` に渡す（テストで札の間隔と待ちを短くするため。CLI のテストは `_slot_kwargs={"gap": 0, "poll": 0.001}` を渡す）。
  - `fetch` のパーサーから `--out` を消し、今のテストの `--out` も外す。
  - `register-task.ps1` の `$IntervalHours` の既定を 1 にし、説明文を「every hour」に。

- [ ] **Step 1: 失敗するテストを書く**（今の `run_fetch` のテストは `run_job` に書き換える。取りこぼし・不正な行・ネットワーク断・HTML の応答のテストは中身を保つ）

```python
def test_only_due_items_fetched_with_15_min_slack(self): ...  # next_due 12:15 fetched at run 12:00; 12:16 not
def test_skipped_items_do_not_change_exit_code(self):          # one item locked by another holder -> skipped, others ok -> main() == 0
def test_slot_wait_timeout_skips_item(self): ...               # slot held elsewhere, job_wait=0.1 -> item in skipped, last_attempt_at unchanged
def test_default_job_wait_is_300(self): ...                    # inspect.signature(run_job).parameters['job_wait'].default == 300
def test_unexpected_error_recorded_and_others_continue(self): ...  # get raises RuntimeError for the first item -> fetch_runs has an error row 'unexpected: ...', second item ok, main() == 1
def test_run_started_at_is_job_start_for_all_items(self): ...
def test_pause_before_fetch(self): ...                        # last_viewed 60 days ago -> paused, not fetched
def test_job_runs_recorded_even_when_nothing_due(self): ...
def test_cards_priced_at_most_every_2h45m(self):
    # run at 12:00 prices cards; run at 13:00 does not; run at 14:45 does
def test_card_requests_go_through_slot(self): ...             # gate called for each card request; a busy slot -> fetch_failed
def test_cli_import_and_exit_codes(self): ...                 # broken config with empty items -> 2; all ok -> 0; a failure -> 1
def test_cli_has_no_report_command(self): ...
```

- [ ] **Step 1b: `tests/test_config.py` の CLI のテストを直す** — `test_cli_config_error_logged`・`test_cli_config_error_exit_2` に `--db <一時ディレクトリ>/market.db` を渡し、`_get` に呼ばれたら失敗する関数を渡す（新しい `fetch` は DB を開いてから取り込むので、渡さないと実際の `data/market.db` を書き換え、`items` が埋まっていれば公式に接続してしまう）。
- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_fetch tests.test_cards tests.test_config -v` / Expected: 新しいテストが FAIL。
- [ ] **Step 3: `run_job`・`gate`・`cli` の `fetch` を実装し、`report` を消す。`register-task.ps1` を直す**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v` / Expected: PASS（`tests/test_report.py` の CLI のテスト 3 件は、ここで消す。`build_report_data`・`render`・`write` のテストは Task 8 まで残す）。
- [ ] **Step 5: Commit** — `git commit -m "feat: hourly job fetches only due items; cards priced every ~3h through the slot"`

---

### Task 7: 検索（`search.py`）

**Files:**
- Create: `rotracker/search.py`
- Test: `tests/test_search.py`

**Interfaces:**
- Consumes: `cards.SEARCH_URL`、`api.fetch_json_list`、`slot.run_with_slot`・`RequestSlot`、`schedule.SEARCH_TTL`、`items.get_item`
- Produces:
  - `class QueryTooShort(Exception)`、`class SearchFailed(Exception)`、`class Crowded(Exception)`
  - `normalize_query(q: str) -> str` — `unicodedata.normalize("NFKC", q).strip()`
  - `search_items(conn, db_path: Path, q: str, *, now: str, get, sleep, slot_kwargs=None, wait_max: float = 60) -> dict` — 戻り値 `{"candidates": [{"item_id": int, "name": str, "status": "active"|"paused"|"none"}], "cached": bool}`。
    - 正規化して 2 文字未満なら `QueryTooShort`。
    - `search_cache` の行が `now - searched_at < SEARCH_TTL`（7 日未満）なら、それを使い `cached=True`。ちょうど 7 日なら問い合わせ直す。
    - 無ければ `run_with_slot(..., fetch_json_list, SEARCH_URL.format(name=quote(q, safe="")), get, sleep)`。`SlotBusy` なら `Crowded`、それ以外の `FetchError` なら `SearchFailed`（どちらも控えない。`SlotBusy` を先に捕まえる）。結果は `make_flag == "0"`（文字列と数の両方を許す）の行だけにし、`item_id` で重複を除き、`(item_id, item_name)` の配列を JSON で控える。
    - `status` は控えに入れず、返すときに `items` から付ける（`removed` と未登録は `"none"`）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_too_short(self): self.assertRaises(QueryTooShort, search_items, conn, db, " ア ", ...)
def test_filters_make_flag_and_dedupes(self): ...  # rows with make_flag "1" dropped, duplicate item_id once
def test_cached_within_7_days_no_http(self): ...   # 6 days 23:59:59 later -> cached True, get not called; exactly 7 days later -> calls again
def test_nfkc_shares_cache(self):                  # Review Focus 2: "ｽｶｲ" and "スカイ" and "　スカイ " hit the same cache row
def test_url_encodes_symbols(self):                # Review Focus 2: "A&B%?" -> URL contains "A%26B%25%3F"
def test_none_means_empty(self):                   # Review Focus 3: b'"none"' -> candidates [], cached afterwards
def test_failure_not_cached(self): ...             # get raises URLError twice -> SearchFailed; search_cache empty
def test_crowded(self): ...                        # slot held -> Crowded
def test_status_annotation(self): ...              # active / paused / removed -> "none" / unknown -> "none"
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_search -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: `rotracker/search.py` を実装する**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest tests.test_search -v` / Expected: PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: item name search with 7-day cache"`

---

### Task 8: ダッシュボードのデータ（`dashboard.py`）

**Files:**
- Create: `rotracker/dashboard.py`、`tests/test_dashboard.py`
- Delete: `rotracker/report.py`、`tests/test_report.py`
- Modify: `rotracker/report_assets/aggregate.js`（`STALE_HOURS` を消す）、`tests/js/aggregate.test.mjs`（`STALE_HOURS` の行を消す）

**Interfaces:**
- Consumes: `items.list_items`・`get_item`、`schedule.item_overdue`・`item_alert`・`job_stale`・`three_hour_schedule_suspected`
- Produces:
  - `item_payload(conn, item_id: int, now: str) -> dict` — 今の `report._item_data` の中身（`item_id`・`name`・`trades`（全期間、今と同じ列の並び）・`last_success_at`・`last_status`・`problems`（直近 7 日））に、`status`・`paused_at`・`overdue`・`alert` を足したもの。`name` は `items.name`、無ければ取引の最新の `item_name`、無ければ `f"ID {item_id}"`。
  - `build_dashboard(conn, now: str) -> dict` — `{"generated_at": now, "job_last_run_at": ..., "job_stale": bool, "schedule_hint": bool, "items": [item_payload ...]}`。`items` は `list_items` の順。`job_last_run_at` は `job_runs` の最新、無ければ `fetch_runs` の `source='job'` の最新の `run_started_at`、どちらも無ければ `None`。`schedule_hint` は `job_runs` の新しい順 3 件で `three_hour_schedule_suspected`。

- [ ] **Step 1: テストを移して足す**（`test_report.py` の `test_build_data_from_fixtures`・`test_trade_tuple_has_adjusted_price`・`test_item_with_runs_but_no_trades`・`test_problems_window_7_days` を、`items` に登録したうえで `build_dashboard` に対して書き直す。`render`・`write`・CLI のテストは移さない）

```python
def test_trades_and_problems_match_old_shape(self): ...  # same trade tuples / problems as the old build_report_data for the fixtures
def test_removed_items_excluded_and_order(self): ...
def test_job_last_run_fallback_ignores_screen_runs(self):
    record_run(conn, RunRecord("2026-12-13T11:00:00", 1, "ok", 1, 1, 0, "none", None, "screen"))
    record_run(conn, RunRecord("2026-12-13T09:00:00", 1, "ok", 1, 1, 0, "none", None, "job"))
    d = build_dashboard(conn, NOW); self.assertEqual(d["job_last_run_at"], "2026-12-13T09:00:00")
def test_no_runs_at_all(self): ...                      # job_last_run_at None, job_stale False
def test_overdue_and_alert_fields(self): ...            # paused -> alert False; failed after resume -> True
def test_schedule_hint(self): ...
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_dashboard -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: `dashboard.py` を実装し、`report.py` と `test_report.py` を消し、`STALE_HOURS` を消す**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v && node --test tests/js/aggregate.test.mjs` / Expected: どちらも PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: dashboard data with job and item status; drop the static report"`

---

### Task 9: サーバー（`server.py`）と `serve` コマンド

**Files:**
- Create: `rotracker/server.py`、`rotracker/report_assets/index.html`
- Modify: `rotracker/cli.py`
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: `dashboard.build_dashboard`・`item_payload`、`items.add_item`・`open_item`・`remove_item`・`import_config_if_empty`、`acquire.attempt_item`、`search.search_items` と例外
- Produces:
  - `make_server(db_path: Path, port: int, *, get=http_get, sleep=time.sleep, now=now_jst, clock=time.time, slot_kwargs=None, screen_wait: float = 60.0) -> ThreadingHTTPServer` — `("127.0.0.1", port)` で待ち受ける。`screen_wait` は画面からの札の待ち（`attempt_item` と `search_items` の `wait_max`）で、`server.screen_wait` として読めるようにする。要求ごとに `db.connect(db_path)` を開いて閉じる。
  - ルート:
    | メソッドとパス | 応答 |
    |---|---|
    | `GET /` | `report_assets/index.html` |
    | `GET /assets/{report.js,aggregate.js,report.css}` | そのファイル（他の名前は 404） |
    | `GET /api/dashboard` | `build_dashboard(conn, now())` |
    | `GET /api/search?q=` | `200 {"candidates", "cached"}`／`400 {"error"}`（短い）／`502`（失敗）／`503`（混み合い） |
    | `POST /api/items` 本文 `{"item_id": int, "name": str}` | `add_item` → `attempt_item(source="screen", attempt_time=None, wait_max=screen_wait)` → `200 {"item": item_payload, "note": None|"busy"|"crowded"}`（`"recent"` は `None` にする）。本文が不正なら 400 |
    | `POST /api/items/{id}/open` | `open_item` → 同上。`ItemNotFound` は 404、`ItemRemoved` は 409 `{"error": "このアイテムは外されています。検索から追加してください"}` |
    | `POST /api/items/{id}/remove` | `remove_item` → `200 {}`。`ItemNotFound` は 404 |
  - すべての要求で `Host` が `localhost:{port}` か `127.0.0.1:{port}` でなければ 403。`POST` と `/api/search` は `X-RO-Tracker: 1` が無ければ 403。CORS のヘッダーは返さない。JSON は `ensure_ascii=False`、`Content-Type: application/json; charset=utf-8`。
  - `cli serve [--port 8765] [--db data/market.db] [--config config.yaml] [--log-dir logs]` — `import_config_if_empty`（`ConfigError` は 2 で終わる）→ `make_server(...).serve_forever()`。起動時に URL をログに出す。
  - `index.html`: 今の `render_report` の骨組み（`#top`・`#status-detail`・`#tiles`・`#detail`）から `<script id="data">` を除き、Chart.js（今の CDN の URL）・`/assets/aggregate.js`・`/assets/report.js`・`/assets/report.css` を読む。

- [ ] **Step 1: 失敗するテストを書く**（空いているポートでスレッドに立て、`http.client` で叩く。HTTP は `FixtureGet`）

```python
def test_dashboard_and_assets(self): ...                  # 200 JSON; /assets/report.js 200; /assets/x.js 404
def test_rejects_wrong_host(self): ...                     # Host: evil.example:PORT -> 403 on GET /api/dashboard
def test_post_needs_header(self): ...                      # POST /api/items without X-RO-Tracker -> 403; search without -> 403
def test_add_fetches_and_counts_as_open(self): ...         # 200, item has trades, last_viewed_at set, fetch_runs source "screen"
def test_open_unknown_404_removed_409_no_fetch(self): ...  # FixtureGet.calls unchanged on 409
def test_remove_twice_ok(self): ...
def test_add_active_or_paused_keeps_order(self): ...
def test_open_recent_returns_without_fetch(self): ...      # within 2h45m -> no HTTP, note None
def test_open_crowded(self): ...                           # slot held by another holder, screen_wait=0.1 -> note "crowded", last_attempt_at unchanged
def test_default_screen_wait_is_60(self): ...              # make_server(...).screen_wait == 60
def test_remove_then_readd_within_guard_no_fetch(self): ...  # add (fetch) -> remove -> add again: FixtureGet.calls grows only once; after now advances 2h45m, add fetches
def test_search_codes(self): ...                           # 400 / 200 / 502 / 503
def test_no_cors_headers(self): ...
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_server -v` / Expected: FAIL。
- [ ] **Step 3: `server.py`・`index.html`・`cli serve` を実装する**（画面からの待ち 60 秒は、テストでは引数で短くできるようにする）
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v` / Expected: PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: local server with dashboard, search, add, open and remove APIs"`

---

### Task 10: 画面（検索・「⋯」メニュー・停止中・更新中・自動の選択）

**Files:**
- Modify: `rotracker/report_assets/report.js`、`rotracker/report_assets/report.css`
- Create: `tests/browser/serve_fixture.py`

**Interfaces:**
- Consumes: Task 9 の API と、`build_dashboard` の形（`job_last_run_at`・`job_stale`・`schedule_hint`・各アイテムの `status`・`paused_at`・`alert`）
- Produces（`report.js` の中）:
  - 読み込み: `fetch("/api/dashboard")` で `data` を得てから今の初期化を行う。`api(path, {method, body})` は常に `X-RO-Tracker: 1` を付ける。
  - `models` の `warn`: `item.alert ? "err" : item.problems.length ? "warn" : null`（`STALE_HOURS` と `!last_success_at` は使わない）。
  - 見出し: `job_last_run_at` が null なら「まだ取得していません」。`job_stale` なら赤で「定期実行が止まっていないか確認してください」。`schedule_hint` なら黄で spec の文言。「最終更新」には `job_last_run_at`。
  - 検索欄（見方の切り替えの右）: Enter かボタンで `GET /api/search`。ドロップダウンに候補と、状態の札（「追跡中」「停止中」「＋追加」）、`cached` なら注記。400・502・503 と 0 件の文言は Global Constraints のとおり。候補を押したとき: 追跡中 → `select(id)` と `openItem(id)`、停止中 → `openItem(id)`、＋追加 → `POST /api/items` でタイルを足して選ぶ。
  - タイル: `status === "paused"` は `.tile.paused`（薄く・点線）で「停止中（M/D から）・開くと再開」。右上に「⋯」ボタン → メニュー「追跡をやめる」→ `confirm()` に spec の文言 → `POST .../remove` → そのタイルを消し、選んでいれば選び直す。
  - 追加（`POST /api/items`）の間も、詳細の見出しに「更新中…」を出し、応答の `note` は `openItem` と同じく出す。
  - 「取得の状態」の表（`renderStatusDetail`）: 「N 時間更新なし」（`STALE_HOURS`）をやめ、`item.overdue` なら「（期限を過ぎても更新なし）」、`last_status === "error"` なら「（直近は失敗）」を注記し、`item.alert` のときに赤にする。停止中のアイテムは「停止中」と書く。
  - `openItem(id)`（人が押したときだけ呼ぶ）: 詳細の見出しに「更新中…」を出して `POST .../open`。応答の `item` でその `model` を作り直して描き直す。`note` が `busy`・`crowded` なら見出しにその文言。409 なら spec の文言を出してタイルを消す。
  - 自動の選択（読み込み時）: `#item-<ID>` が追跡中・停止中のどちらかならそれ（停止中なら詳細の見出しに「停止中・タイルを押すと再開」）。そうでなければ最初の追跡中。追跡中が無ければ何も選ばず、0 件なら「検索から追加してください」、停止中だけなら「検索から追加するか、停止中のタイルを押して再開してください」。**読み込み時は `openItem` を呼ばない**。
  - `tests/browser/serve_fixture.py`: 先頭でリポジトリの根を `sys.path` に足す。一時ディレクトリに DB を作り、fixture の 25865・470469 と、カードの 300585（`FixtureGet.card_trades`）の 3 アイテムを入れて `items` に登録する（300585 は `paused`、`name="トリスカード"`）。`--all-paused` を付けると 3 つとも `paused` にする。`FixtureGet` と同じ偽の HTTP（検索はどの語句にも `tests/fixtures/search_name_tris_card.json` を返す）で `make_server` を立てる。`python3 tests/browser/serve_fixture.py --port 8799` で起動（自分のリポジトリのコードなので `-I` は付けない。付けると `rotracker` を import できない）。

- [ ] **Step 1: 画面を実装する**（計算は `ROAgg` のまま。見た目はモックアップに合わせる）
- [ ] **Step 2: JS のテストが通ることを確かめる** — Run: `node --test tests/js/aggregate.test.mjs` / Expected: PASS。
- [ ] **Step 3: ブラウザで確かめる**（playwright-cli、1280×800、`serve_fixture.py` に対して）。それぞれスクリーンショットを撮って見る:
  1. 見出しの行（検索欄を含む）とタイル 3 枚が、最初の画面に収まる。
  2. 「トリス」の検索で、ドロップダウンに候補と状態の札が出る。2 文字未満で案内が出る。
  3. 「⋯」→「追跡をやめる」→ 確認 → タイルが消える。
  4. 停止中のタイルが薄い点線で出て、押すと「更新中…」の後に通常のタイルに戻る。
  5. ページを読み込んだだけでは `/open` への要求が無い（playwright の network の記録で確かめる）。
  6. `--all-paused` で立てると何も選ばれず、「検索から追加するか、停止中のタイルを押して再開してください」と出る。
  7. 追加の後に「更新中…」が出て、終わると詳細が描かれる。
- [ ] **Step 4: Commit** — `git commit -m "feat: dashboard reads the API; search, stop tracking, paused tiles"`

---

### Task 11: 起動スクリプトと README

**Files:**
- Create: `scripts/open-dashboard.ps1`
- Modify: `README.md`

**Interfaces:**
- Produces:
  - `open-dashboard.ps1`（`param([string]$Distro = "Ubuntu", [string]$RepoPath = "/home/rurute/workspaces/ro-market-tracker", [int]$Port = 8765)`）: `Invoke-WebRequest http://localhost:$Port/ -TimeoutSec 2` が通れば開くだけ。通らなければ `Start-Process wsl.exe -ArgumentList "-d $Distro -- sh -c 'cd $RepoPath && exec /usr/bin/python3 -m rotracker serve --port $Port'" -WindowStyle Minimized` で起動し、最大 10 秒、通るまで待ってから `Start-Process "http://localhost:$Port/"`。
  - README: 「アイテムの指定（config.yaml）」を「画面で検索して追加」に置き換え（`config.yaml` は最初の 1 回だけ取り込み、その後は消してよい）、`serve` と `open-dashboard.ps1`、「⋯」でやめる・60 日で自動停止、取得の間隔（期限・2 時間 45 分・順番札）、タスクを 1 時間ごとに登録し直す手順、`report` を廃止したこと、届かないときの確認（`.wslconfig` の `localhostForwarding=true`、Windows から `curl http://localhost:8765/`）、終了コード（見送りは数えない）、テストのコマンド。

- [ ] **Step 1: スクリプトと README を書く**
- [ ] **Step 2: 実機で確かめる**（Review Focus 1）: WSL から `powershell.exe -ExecutionPolicy Bypass -File scripts/open-dashboard.ps1` を実行し、Windows のブラウザでダッシュボードが開くこと。2 回目の実行で、サーバーを二重に起動しないこと。
- [ ] **Step 3: 全部のテスト** — Run: `python3 -m unittest discover -s tests -v && node --test tests/js/aggregate.test.mjs` / Expected: PASS。
- [ ] **Step 4: Commit** — `git commit -m "docs: serve, search-based tracking and the hourly task"`

## レビューの記録

このプロジェクトでは、plan のレビューを新しく起動した別の Claude のエージェントで行う（ユーザーの指示）。分類は D・S・H。

- 1 回目（HEAD d060b2b）: CHANGES_REQUESTED。D 10 件（CLI のテストが実 DB と公式に触れるおそれ、取り込みの名前、経過時間 0、失敗時の間隔、札待ちと検索失敗の区別、画面の待ちの差し替え、7 日の境目、spec のテストの抜け、画面の漏れ、`-I`）を直した。S 1 件（想定外のエラーを記録して次へ）はユーザーが採った。
- 2 回目（HEAD 54a3835）: CHANGES_REQUESTED。D 2 件（想定外のエラーが赤に出ない、sqlite3.Row とタプルの比較）を直した。S 3 件・H 1 件（カードの相場の決まりの維持、CLI テストの札の差し替え、fixture のカード名、helpers の import と `--out`）はユーザーが採った。
- 3 回目（HEAD 9d8131a）: APPROVE。S 4 件・H 1 件（札を必ず返す、Task 5 のテストが後の関数を使う、記録と items の食い違い、`now()` を 1 回、カードの例外の置き場所と札の設定）は、ユーザーの指示で Claude の案どおり反映し、再レビューは行わずに打ち切った。
- 残る限界: レビューは plan の文と今のコードの読みに基づき、実装はしていない。各コミットでテストが通るかは推論。WSL の実機と公式の API は確かめていない。
- ユーザーの承認: 2026-12-13、「採って打ち切りで、タスクごとに別のエージェントで」（実行の方法は Subagent-driven）。
