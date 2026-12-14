# インストーラと自動更新 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Inno Setup のユーザーごとのインストーラ（とアンインストーラ）を作り、入れたアプリが GitHub Releases から新しい版を見つけて裏で取り、「再起動して更新」または終了時に入れ替えるようにする。

**Architecture:** 更新の流れ（確認・版の比較・ダウンロード・照合・失敗の記録・状態）は OS に依らない `rotracker/updater.py` に置き、HTTP・時計・setup の起動・mutex は差し替えられる形にして WSL でテストする。定期の確認は今の `JobLoop` を使う。`AppController` が更新の流れを持ち、`server.py` が `/api/update*` を出し、`app.py`（Windows だけ）が mutex・setup の起動・終了の理由の区別をつなぐ。インストーラは `packaging/installer.iss` で、ビルドのスクリプトとワークフローが zip と一緒に作る。

**Tech Stack:** Python 3.12、`urllib.request`、`hashlib`、ctypes（Win32 の mutex）、Inno Setup 6（runner の 6.7.1）、PowerShell 5.1、GitHub Actions、`unittest`。

**Spec:** `docs/superpowers/specs/2026-12-14-installer-update-design.md`

## Global Constraints

- 入れ先 `{localappdata}\Programs\ROMarketTracker`、`PrivilegesRequired=lowest`、`AppId` は固定の GUID、`CloseApplications=no`、`SetupMutex` ディレクティブは使わない。
- mutex の名前: アプリ `Local\ROMarketTracker`（今のまま）、取得 `Local\ROMarketTrackerFetch`、setup `Local\ROMarketTrackerSetup`。
- 版の確認の先: `https://api.github.com/repos/rurute/ro-market-tracker/releases/latest`。環境変数 `ROTRACKER_UPDATE_URL` があればそちら（そのときだけ `http://` も許す）。ヘッダー `User-Agent: ROMarketTracker/<版>`、`Accept: application/vnd.github+json`。タイムアウト 30 秒。システムのプロキシに従う。
- setup の添付の名前: `ROMarketTracker-setup-<版>.exe`。照合は添付の `digest`（`sha256:<16進>`）。
- 時間: 起動の 60 秒後に 1 回、その後 6 時間（21600 秒）ごと。setup の待ち 60 秒。同じ版の失敗 3 回で終了時の入れ替えをやめる。
- 置き場所: `%LOCALAPPDATA%\ROMarketTracker\updates\`（setup・`.part`・`attempt.json`）、setup のログ `%LOCALAPPDATA%\ROMarketTracker\logs\setup-<版>.log`。
- setup の引数: ボタン `/SILENT /SUPPRESSMSGBOXES /NORESTART /LOG="<log>" /RELAUNCH=1`、終了時 `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="<log>"`。
- 文言（そのまま使う）:
  - ヘッダー `ready`: 「更新の準備ができました v{latest}」＋ボタン「再起動して更新」
  - ヘッダー `notify`: 「新しい版 v{latest} があります」＋ボタン「ダウンロードのページを開く」
  - 失敗: 「v{version} に更新できませんでした。ログ: {log}」
  - 取得中: 「取得の途中です。終わってから押してください」
  - 最新: 「最新です」／確認中: 「確認しています…」／ダウンロード中: 「ダウンロードしています… {percent}%」
  - setup を起動できない: 「更新を始められませんでした: {理由}」
  - アプリ起動時に setup がいる: 「更新しています。少し待ってから開いてください」
  - 2 つ目の setup: 「更新の途中です。少し待ってからもう一度開いてください」
  - `AppMutex` の文言: 「RO 相場トラッカーが動いているか、取得の途中です。アプリを終了するか、少し待ってから OK を押してください」
  - アンインストールでデータを消すか: 「データ（%LOCALAPPDATA%\ROMarketTracker）も消しますか？」（既定「いいえ」）
- 取得・DB・計算は変えない。pywebview・pystray を import するのは `app.py` だけ。`app.py` はテストで import しない。
- テストは `python3 -m unittest discover -s tests`（WSL）。

## Review Focus

1. **GitHub が JSON でない答え・403（回数の上限）・接続の失敗を返す**: 自動の確認では何も出さず `idle` のまま、手で押したときだけ `error` と理由。テストは Task 3 `test_check_failure_silent_when_auto` / `test_check_failure_shown_when_manual`。
2. **新しい版の Release に setup の添付か `digest` が無い**: 入れたアプリでも `notify` に落ち、何も取ってこない。テストは Task 2 `test_pick_release_without_digest_is_notify_only` と Task 3 `test_installed_without_digest_notifies`。
3. **ダウンロードの途中で書けない・切れる・中身が違う**: `.part` が残らず、`ready` にならず、次の確認で取り直す。テストは Task 3 `test_download_error_removes_part` / `test_digest_mismatch_removes_file`。
4. **Windows のシャットダウン・サインアウトで終わるときに準備ができている**: setup を起動しない。テストは Task 4 `test_no_install_on_system_exit`。
5. **版の文字の並び**: `v0.10.0` は `0.9.0` より新しい、`v1.0.0-beta`・`1.0`・`latest` は無視する。テストは Task 2 `test_parse_version`。

---

### Task 1: mutex の部品、`fetch` の mutex、`unregister`

**Files:**
- Create: `rotracker/mutexes.py`
- Modify: `rotracker/cli.py`
- Test: `tests/test_mutexes.py`、`tests/test_cli.py`

**Interfaces:**
- Produces（`rotracker/mutexes.py`）:
  - `APP = "Local\\ROMarketTracker"`、`FETCH = "Local\\ROMarketTrackerFetch"`、`SETUP = "Local\\ROMarketTrackerSetup"`
  - `class Mutexes(Protocol)`: `hold(name: str) -> object | None`（作って持つ。返り値は `release` に渡す handle。Windows 以外・失敗は `None`）、`exists(name: str) -> bool`（その名前の mutex がいまあるか。`OpenMutexW(SYNCHRONIZE, False, name)` が成功するか）、`release(handle: object | None) -> None`
  - `class WinMutexes`（ctypes。`os.name != "nt"` では `hold`→`None`、`exists`→`False`）
  - `class FakeMutexes`（テスト用: `present: set[str]`、`held: list[str]`、`released: list[str]`）
  - `def held_then_setup_absent(m: Mutexes, own: str) -> object | None | Literal[False]` — 自分の `own` を先に `hold` し、その後で `exists(SETUP)` を見る。setup があれば自分のを `release` して `False`。無ければ handle（`None` もありうる）を返す。
- Produces（`cli.py`）: サブコマンド `unregister`。`main(..., _mutexes: Mutexes | None = None, _backend=None)` のテスト用の差し替え口。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_mutexes.py`:
```python
def test_held_then_setup_absent_order(self):
    m = FakeMutexes()
    h = held_then_setup_absent(m, FETCH)
    self.assertIsNot(h, False)
    self.assertEqual(m.held, [FETCH])          # own first
def test_setup_present_releases_own(self):
    m = FakeMutexes(present={SETUP})
    self.assertIs(held_then_setup_absent(m, FETCH), False)
    self.assertEqual(m.released, [FETCH])
```
`FakeMutexes.exists` は呼ばれた順を `m.calls` に `("hold", name)` / `("exists", name)` で残し、順のテストでは `m.calls == [("hold", FETCH), ("exists", SETUP)]` を見る。

`tests/test_cli.py` に足す:
```python
def test_frozen_fetch_exits_0_when_setup_running(self):
    # frozen(); FakeMutexes(present={SETUP}); run_job_logged を mock
    self.assertEqual(cli.main(["fetch"], _mutexes=m, _get=FixtureGet()), 0)
    run_job.assert_not_called(); self.assertEqual(m.released, [FETCH])
def test_frozen_fetch_holds_fetch_mutex_until_done(self):
    # run_job_logged の mock の中で m.held == [FETCH] かつ m.released == []、終わった後 m.released == [FETCH]
def test_dev_fetch_takes_no_mutex(self):   # not frozen → m.calls == []
def test_unregister_deletes_task_and_run(self):
    b = FakeBackend(task=r'"C:\x\ROMarketTracker.exe"', run=r'"C:\x\ROMarketTracker.exe" --minimized')
    self.assertEqual(cli.main(["unregister"], _backend=b), 0)
    self.assertIsNone(b.task_command()); self.assertIsNone(b.run_value())
def test_unregister_nothing_registered_returns_0(self):
def test_unregister_failure_returns_1_and_tries_both(self):
    b = FakeBackend(task="x", run="y", fail={"delete_task"})
    self.assertEqual(cli.main(["unregister"], _backend=b), 1)
    self.assertIsNone(b.run_value())       # run still deleted
def test_unregister_not_frozen_returns_2(self):  # stderr に APP_ONLY_MESSAGE、backend に触れない
def test_unregister_does_not_touch_settings(self):  # settings.json の中身が前後で同じ
```

- [ ] **Step 2: 失敗を確かめる**

Run: `python3 -m unittest tests.test_mutexes tests.test_cli -v`
Expected: FAIL（`rotracker.mutexes` が無い、`unregister` が無い）

- [ ] **Step 3: `rotracker/mutexes.py` と `cli.py` を実装する**

- `WinMutexes.hold` は `CreateMutexW(None, False, name)`、`exists` は `OpenMutexW(0x00100000, False, name)` で handle が取れたら閉じて `True`。
- `cli.main`: `fetch` は `is_frozen()` のときだけ `held_then_setup_absent(mutexes, FETCH)` を通し、`False` なら `log.info("setup is running; skip this fetch")` で 0。ジョブの後に `release`（`finally`）。
- `unregister`: 引数は取らない（`--log-dir` も無い）。今の `main` の共通の `setup_logging(args.log_dir, ...)` の前で分け、`is_frozen()` でなければ `APP_ONLY_MESSAGE` で 2。frozen なら `setup_logging(paths.log_dir, _today)` の後、`delete_task()` と `delete_run()` を**両方**試し（片方の例外で止めない）、無いものは何もしない（今の backend の `delete_*` が「無い」を成功として扱うかを確かめ、扱わなければ `task_command()` / `run_value()` が `None` のときは呼ばない）。どちらかが例外なら `log.error` して 1。mutex は取らない。`_backend` が無ければ `registrations.OsBackend()`。

- [ ] **Step 4: 通ることを確かめる**

Run: `python3 -m unittest discover -s tests`
Expected: すべて OK

- [ ] **Step 5: Commit**

```bash
git add rotracker/mutexes.py rotracker/cli.py tests/test_mutexes.py tests/test_cli.py
git commit -m "feat: fetch mutex, setup-mutex check and unregister subcommand (#5)"
```

---

### Task 2: Release の読み取りと版の比較（`updater.py` の純粋な部分）

**Files:**
- Create: `rotracker/updater.py`
- Modify: `rotracker/paths.py`（`AppPaths` に **property** `updates_dir -> Path`（`self.data_dir / "updates"`）を足す。欄にはしない: `tests/test_appcore.py` などが `AppPaths(...)` を位置引数 5 個で作っているため）
- Test: `tests/test_updater.py`、`tests/test_paths.py`

**Interfaces:**
- Produces（`rotracker/updater.py`）:
  - `DEFAULT_URL`、`ENV_URL = "ROTRACKER_UPDATE_URL"`、`FIRST_DELAY = 60.0`、`INTERVAL = 21600.0`、`MAX_FAILURES = 3`、上の文言の定数（`MSG_*`）
  - `parse_version(s: str) -> tuple[int, int, int] | None` — 先頭の `v` を一つだけ外し、`^\d+\.\d+\.\d+$` のときだけ。
  - `setup_name(version: str) -> str` — `f"ROMarketTracker-setup-{version}.exe"`
  - `@dataclass(frozen=True) class Release`: `version: str`、`html_url: str`、`setup_url: str | None`、`sha256: str | None`（小文字の 16 進 64 文字）
  - `pick_release(body: object, current: str, allow_http: bool) -> Release | None` — 新しくなければ（壊れた形も）`None`。`html_url` が許されない形なら `None`。添付が無い／`digest` が `sha256:` で始まらない／`browser_download_url` が許されない形なら `setup_url`・`sha256` を `None` に。
  - `update_source(env: Mapping[str, str]) -> tuple[str, bool]` — `(env[ENV_URL], True)` か `(DEFAULT_URL, False)`（空文字の `ROTRACKER_UPDATE_URL` は無いものとする）
  - `url_allowed(url: object, allow_http: bool) -> bool` — `https://` で始まる文字列か、`allow_http` のとき `http://` も
  - `setup_args(silent: bool, relaunch: bool, log: Path) -> list[str]`（Global Constraints の引数。`/LOG=` は `f'/LOG={log}'` の一つの要素。引用符は `subprocess` に任せる）

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_parse_version(self):
    self.assertEqual(parse_version("v0.10.0"), (0, 10, 0))
    self.assertGreater(parse_version("v0.10.0"), parse_version("0.9.0"))
    for bad in ("v1.0.0-beta", "1.0", "latest", "vv1.0.0", "", " 1.0.0"):
        self.assertIsNone(parse_version(bad))
def test_pick_release_newer_with_setup(self):
    r = pick_release(REL("v0.2.0", digest="sha256:" + "ab" * 32), "0.1.0", False)
    self.assertEqual((r.version, r.sha256, r.setup_url), ("0.2.0", "ab" * 32, URL))
def test_pick_release_same_or_older_is_none(self):  # "v0.1.0" / "v0.0.9" と current "0.1.0"
def test_pick_release_without_digest_is_notify_only(self):  # digest 無し・別名の添付だけ → setup_url None
def test_pick_release_rejects_http_unless_allowed(self):  # http の html_url → None; allow_http=True なら Release
def test_update_source(self):  # {} → (DEFAULT_URL, False); {ENV_URL: "http://127.0.0.1:8000/latest.json"} → (その URL, True); {ENV_URL: ""} → (DEFAULT_URL, False)
def test_pick_release_garbage(self):  # None, [], {"tag_name": 5}, {} → None
def test_setup_args(self):
    self.assertEqual(setup_args(False, True, Path("L")),
        ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=L", "/RELAUNCH=1"])
    self.assertEqual(setup_args(True, False, Path("L")),
        ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=L"])
```
`REL(tag, digest=None, name=None)` はテストの中の小さな関数で、GitHub の形（`tag_name`、`html_url`、`assets: [{name, browser_download_url, digest}]`）を作る。

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_updater -v` / Expected: FAIL（モジュールが無い）
- [ ] **Step 3: 実装する**（上の Interfaces どおり。`tests/test_paths.py` に `updates_dir` のテストを 1 つ足す）
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests` / Expected: すべて OK
- [ ] **Step 5: Commit** — `git commit -m "feat: parse GitHub releases and compare versions (#5)"`

---

### Task 3: 更新の流れ（`Updater`）

**Files:**
- Modify: `rotracker/updater.py`
- Test: `tests/test_updater.py`

**Interfaces:**
- Consumes: Task 2 のすべて。`rotracker.jobloop.JobLoop`。
- Produces:
  - `class Updater`:
    ```python
    def __init__(self, *, current: str, kind: str,            # "installed" | "zip"
                 updates_dir: Path, log_dir: Path,
                 url: str, allow_http: bool,
                 get_json: Callable[[str], object],           # raises on any failure
                 download: Callable[[str, Path, Callable[[int, int | None], None]], None],
                 now: Callable[[], str]): ...
    def startup(self) -> None             # 片付け + attempt.json の判定。アプリの起動時に 1 回
    def check(self, manual: bool) -> None # 確認 →（installed なら）使い回しかダウンロード → 照合
    def status(self) -> dict              # /api/update の形（available は server 側で足さない: ここで True）
    def prepare_install(self) -> Path | str  # 直前の照合。OK なら setup の Path、だめならエラーの文言（ファイルは消して状態は idle に）
    def record_attempt(self, log: Path) -> None   # attempt.json に {version, log, failures, pending: true}
    def auto_install_allowed(self) -> bool        # ready かつ failures < MAX_FAILURES
    def log_path(self) -> Path                    # log_dir / f"setup-{latest}.log"
    ```
  - `status()` の形: `{"available": True, "status": "idle"|"checking"|"downloading"|"ready"|"notify"|"error", "current": str, "latest": str|None, "percent": int|None, "release_url": str|None, "message": str|None}`。前の入れ替えの失敗があれば、`ready`・`notify` のときも `message` に失敗の文言を入れる。
  - `http_get_json(url: str, current: str) -> object` と `http_download(url: str, dest: Path, progress) -> None` — 本物の HTTP（`get_json` は Global Constraints のヘッダー・30 秒。`download` は `User-Agent` だけ付け（`Accept` は既定）、30 秒、64 KiB ずつ書き、`Content-Length` があれば合計を渡す）。テストでは使わない。
  - `install_kind(exe: Path) -> str` — 同じフォルダに `unins000.exe` があれば `"installed"`、無ければ `"zip"`。

決まり（spec 3 から）:
- 確認は排他（`threading.Lock` を non-blocking で取り、取れなければ何もしない）。状態（status・latest・percent・message・release など）は別の `threading.Lock` で守る（HTTP のスレッドと更新の `JobLoop` のスレッドが読み書きする）。
- `check()` は始めに同期で `status = "checking"`（`ready` でないとき）。`mark_checking() -> None` も同じことだけをする（Task 4 が使う）。`ready` の間は `check` は何もしない（手で押しても `ready` のまま）。
- 自動の確認の失敗は `idle` のまま（ログだけ）、手の確認の失敗は `error` と `message`。新しい版が無ければ手のときだけ `message = "最新です"`。
- `kind == "zip"` か `setup_url is None` なら `notify`。
- ダウンロード: `updates_dir/<name>.part` に書く → SHA-256 → 合えば `os.replace` で `<name>` → `ready`。合わない・例外なら `.part` と `<name>` を消し、自動なら `idle`、手なら `error`。
- 使い回し: `<name>` がすでにあれば計り直し、合えば取らずに `ready`、合わなければ消して取り直す。
- `startup()`: `updates_dir` の `*.part` と、名前から読める版が `current` 以下の `ROMarketTracker-setup-*.exe` を消す（`OSError` は `log.warning` して続ける）。`attempt.json` が `pending: true` で `version > current` なら `failures += 1`、`pending: false` にして書き戻し、失敗の文言を出す状態にする。`version <= current` なら消す。壊れていれば消す。
- `record_attempt`: 同じ版の前の `failures` を引き継ぐ（違う版なら 0）。
- `cancel_attempt() -> None`: 直前の `record_attempt` を戻す（`pending: false`。setup を起動できなかったときに、次の起動で失敗に数えないため）。
- `allow_http: bool` を属性として持つ（Task 4 の `url_allowed` で使う）。

- [ ] **Step 1: 失敗するテストを書く**（`FakeNet`: `get_json` は渡した値を返すか例外、`download` は渡した bytes を書くか途中で例外。`tempfile` の `updates_dir`）

```python
def test_check_downloads_and_becomes_ready(self):
    u = make(kind="installed", release=REL("v0.2.0", digest=sha(DATA)), payload=DATA)
    u.check(manual=False)
    self.assertEqual(u.status()["status"], "ready")
    self.assertTrue((self.dir / setup_name("0.2.0")).exists())
    self.assertFalse(list(self.dir.glob("*.part")))
def test_check_failure_silent_when_auto(self):       # get_json raises → status idle, message None
def test_check_failure_shown_when_manual(self):      # → error, message に理由
def test_up_to_date_manual_says_so(self):            # → idle, "最新です"
def test_zip_kind_notifies_without_download(self):   # download 呼ばれない、notify、release_url
def test_installed_without_digest_notifies(self):
def test_download_error_removes_part(self):          # download が途中で OSError → .part 無し、idle
def test_digest_mismatch_removes_file(self):         # 違う bytes → ファイル無し、手なら error
def test_ready_skips_further_checks(self):           # ready の後 check → get_json 呼ばれない
def test_reuses_verified_download(self):             # 先にファイルを置く → download 呼ばれず ready
def test_reuse_with_wrong_hash_redownloads(self):
def test_startup_cleans_old_and_part(self):          # 0.1.0 以下の setup と .part が消え、0.2.0 は残る
def test_startup_cleanup_ignores_locked_file(self):  # Path.unlink を mock で PermissionError → 例外にならず他は消える
def test_attempt_failed_is_reported_and_counted(self):
    # record_attempt → 同じ current で新しい Updater.startup() → failures 1、status の message に
    # "v0.2.0 に更新できませんでした。ログ: ..."
def test_attempt_succeeded_is_removed(self):         # current を 0.2.0 にして startup → attempt.json 無し
def test_auto_install_stops_after_three_failures(self):  # 3 回 record_attempt+startup → auto_install_allowed() False、ready は出る
def test_prepare_install_rechecks_hash(self):        # ready 後にファイルを書き換え → str が返り、ファイル無し、idle
def test_cancel_attempt_not_counted(self):          # record_attempt → cancel_attempt → startup → failures 0、失敗の文言なし
def test_check_sets_checking_synchronously(self):  # get_json の中で status()["status"] == "checking"
def test_install_kind(self):                         # unins000.exe の有無
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_updater -v` / Expected: FAIL
- [ ] **Step 3: `Updater` と `http_get_json` / `http_download` / `install_kind` を実装する**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests` / Expected: すべて OK
- [ ] **Step 5: Commit** — `git commit -m "feat: updater state machine: check, download, verify, attempts (#5)"`

---

### Task 4: `AppController` と `/api/update*`

**Files:**
- Modify: `rotracker/appcore.py`、`rotracker/server.py`
- Test: `tests/test_appcore.py`、`tests/test_server.py`

**Interfaces:**
- Consumes: Task 1 の `Mutexes`・`FETCH`、Task 3 の `Updater`、`setup_args`。
- Produces:
  - `AppController.__init__(..., updater: Updater | None = None, mutexes: Mutexes | None = None, launch: Callable[[Path, list[str]], None] | None = None)` — `launch(setup, args)` は app.py が渡す（親から切り離して起動。失敗は例外）。
  - `AppController.system_exit: bool`（Windows のサインアウト等で終わるとき app.py が立てる）
  - `AppController._install_launched: bool` — setup を起動したら立てる（ロックの中で）。立っていれば `install_update` は `{"ok": False, "message": None}` を返して何もせず、`final_install` も何もしない（「再起動して更新」の後に終了時の入れ替えでもう 1 本起動しないように。二重押しも同じ）。
  - `check_update() -> None` — `updater.mark_checking()` を同期で呼んでから、別スレッドで `updater.check(True)`（`/api/update/check` が返す状態が `checking` になり、画面の読み直しが始まるように）。
  - `startup()` で `updater.startup()` と、更新の `JobLoop(lambda: updater.check(False), first_delay=FIRST_DELAY, interval=INTERVAL)` の開始（`updater` があるときだけ。`shutdown()` で止める）。
  - `install_update() -> dict` — `{"ok": bool, "message": str|None}`。順に: `mutexes.exists(FETCH)` なら `MSG_BUSY` で ok False → `prepare_install()` が文言なら ok False → `record_attempt(log)` → `launch(path, setup_args(False, True, log))`（例外なら `cancel_attempt()` して「更新を始められませんでした: …」で ok False）→ `_install_launched = True` → `quit()`。
  - `final_install() -> None` — `shutdown()` の**後**に app.py が呼ぶ。`updater` があり、`not system_exit`、`auto_install_allowed()`、`not mutexes.exists(FETCH)` のときだけ、`prepare_install()` → `record_attempt` → `launch(path, setup_args(True, False, log))`。`launch` の例外は `cancel_attempt()` してログだけ。
  - `AppHooks` に `update_status: Callable[[], dict] | None = None`、`update_check: Callable[[], None] | None = None`、`update_install: Callable[[], dict] | None = None`、`open_url: Callable[[str], None] | None = None` を足す（既定 `None`。今のテストと `serve_fixture.py` を壊さない）。
  - server: `GET /api/update`（今の `GET /api/settings` と同じく専用ヘッダー必須）→ hooks か `update_status` が無ければ `{"available": False, "current": __version__}`。`POST /api/update/check`（`update_check`＝`check_update` を呼び、すぐ `update_status()` を返す）、`POST /api/update/install`（`update_install()` の結果。ok なら 200、でなければ 409）、`POST /api/update/open-page`（今の `status()["release_url"]` を `open_url` に渡す。URL はクライアントから受け取らない）。POST は専用ヘッダー必須。無いときは 404（今の `/api/settings` の POST と同じ）。
  - `open_url` は app.py で `os.startfile`。開く前に appcore で `url_allowed(url, updater.allow_http)` を確かめる。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_appcore.py`（`FakeUpdater` は `prepare_install`・`record_attempt`・`auto_install_allowed`・`log_path`・`status`・`check`・`startup` を記録する偽物。`launch` は `mock.Mock`）:
```python
def test_install_update_launches_with_relaunch_then_quits(self):
    c.install_update()
    launch.assert_called_once_with(SETUP, setup_args(False, True, LOG))
    self.assertTrue(c.quitting); self.assertIn("destroy", window.calls)
    self.assertEqual(updater.calls[:2], ["prepare_install", "record_attempt"])
def test_no_final_install_after_install_update(self):  # install_update → final_install → launch は 1 回だけ
def test_install_update_twice_launches_once(self):     # 2 回目は ok False、launch 1 回
def test_launch_error_cancels_attempt(self):           # launch が OSError → updater.calls に "cancel_attempt"
def test_check_update_marks_checking_before_thread(self):
def test_install_update_refused_while_fetching(self):   # FakeMutexes(present={FETCH}) → MSG_BUSY、launch 呼ばれない、record されない
def test_install_update_launch_error_keeps_running(self):  # launch が OSError → ok False、quitting False
def test_install_update_prepare_failure(self):           # prepare が文言 → ok False、launch 無し
def test_final_install_on_user_quit(self):               # launch(SETUP, setup_args(True, False, LOG))
def test_no_install_on_system_exit(self):                # system_exit True → launch 無し
def test_no_final_install_after_three_failures(self):    # auto_install_allowed False → launch 無し
def test_no_final_install_while_fetching(self):
def test_update_loop_started_and_stopped(self):          # startup で loop 開始、shutdown で停止（FakeLoop を差す口を作る）
def test_open_url_rejects_non_https(self):
```
`tests/test_server.py`:
```python
def test_update_unavailable_without_hooks(self):   # GET /api/update → {"available": False, "current": __version__}
def test_update_status_passthrough(self):
def test_update_requires_header(self):             # GET と 3 つの POST とも ヘッダー無しで 403
def test_update_install_conflict(self):            # ok False → 409 と message
def test_open_page_uses_status_url(self):          # open_url が status の release_url で呼ばれる。body の url は無視
```

- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_appcore tests.test_server -v` / Expected: FAIL
- [ ] **Step 3: 実装する**（Interfaces どおり。更新の `JobLoop` は取得の `loop` とは別のもの。差し替え口 `make_update_loop: Callable[[Callable[[], object]], JobLoop] | None` を `__init__` に足してテストで `FakeLoop` を渡す）
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests` / Expected: すべて OK
- [ ] **Step 5: Commit** — `git commit -m "feat: update hooks in the app controller and /api/update* (#5)"`

---

### Task 5: 画面（ヘッダーと ⚙）

**Files:**
- Modify: `rotracker/report_assets/report.js`、`rotracker/report_assets/report.css`
- Modify: `tests/browser/serve_fixture.py`（`--update ready|notify|downloading|error|uptodate` で偽の `update_status` などを渡す）

**Interfaces:**
- Consumes: Task 4 の `/api/update*` の形。

- [ ] **Step 1: `serve_fixture.py` に `--update` を足す**（`--mode` と同じく `AppHooks` に偽の関数を入れる。`install` は `{"ok": False, "message": "取得の途中です。終わってから押してください"}` を返す）
- [ ] **Step 2: report.js を変える**
  - `const update = { info: null, timer: null }`。`loadUpdate()` は `GET /api/update` を読んで `renderTop()` と（開いていれば）`renderSettings()`。呼ぶのは: 起動時、⚙ を開いたとき、今の `reload()` の後。⚙ が開いていて `status` が `checking` / `downloading` の間は 2 秒ごと（`setTimeout`。⚙ を閉じたら止める）。
  - ヘッダー（`renderTop` の `parts`、最終更新の前）: `ready` なら `el("span", {class: "state upd"}, "● 更新の準備ができました v{latest}", button「再起動して更新」)`、`notify` なら「新しい版 v{latest} があります」＋「ダウンロードのページを開く」。`message`（失敗）があれば同じ所に `state warn` で。`available: false` なら何も出さない。
  - 「再起動して更新」: `POST /api/update/install`。ok でなければ `message` をヘッダーに赤で出す（次の `loadUpdate` まで）。
  - ⚙（`renderSettings` の版の横）: `available` なら「更新を確認」ボタン（`POST /api/update/check` → 返った状態で描き直し → 2 秒ごとの読み直しを始める）。下に状態の一行（Global Constraints の文言）。`ready` の行には「再起動して更新」。開発（`available: false`）では今のとおり版だけ。
  - `report.css`: `.state.upd`（今の `ok` と同じ系統の落ち着いた色。赤・黄は使わない）とボタンの間隔だけ。
- [ ] **Step 3: ブラウザで確かめる**

Run: `python3 tests/browser/serve_fixture.py --port 8799 --mode tray --update ready`（`notify`・`downloading`・`error`・`uptodate` と、`--update` 無し・`--mode` 無しでも）を開き、`playwright-cli` で各状態のヘッダーと ⚙ を撮る。
Expected: 各状態が文言どおりに出る。`--mode` 無しではヘッダーに更新の表示が無く、⚙ は版だけ。「再起動して更新」でヘッダーに「取得の途中です。終わってから押してください」。

- [ ] **Step 4: 全テスト** — Run: `python3 -m unittest discover -s tests && node --test tests/js/` / Expected: OK
- [ ] **Step 5: Commit** — `git commit -m "feat: update banner and check button in the dashboard (#5)"`

---

### Task 6: `app.py` をつなぐ（Windows だけ）

**Files:**
- Modify: `rotracker/app.py`

**Interfaces:**
- Consumes: Task 1 の `WinMutexes`・`APP`・`SETUP`、Task 3 の `Updater`・`http_get_json`・`http_download`・`install_kind`・`DEFAULT_URL`・`ENV_URL`、Task 4 の `AppController` の引数と `system_exit`・`final_install`、`AppHooks` の新しい欄。

- [ ] **Step 1: 起動の順を変える**
  - 今の `CreateMutexW(APP)` の**後**、`already` でないときに `WinMutexes().exists(SETUP)` を見る。あれば `_message("更新しています。少し待ってから開いてください", MB_ICONINFORMATION)` で 1 を返す（`finally` で APP の mutex を閉じる。今のまま）。
  - `MUTEX_NAME` は `mutexes.APP` を使う。
- [ ] **Step 2: `Updater` を作って `AppController` に渡す**
  - `url = os.environ.get(ENV_URL) or DEFAULT_URL`、`allow_http = ENV_URL in os.environ`。`kind = install_kind(Path(sys.executable))`。`Updater(current=__version__, kind=kind, updates_dir=paths.updates_dir, log_dir=paths.log_dir, url=url, allow_http=allow_http, get_json=lambda u: http_get_json(u, __version__), download=http_download, now=now_jst)`。
  - `launch(setup, args)`: `subprocess.Popen([str(setup), *args], creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB, close_fds=True)`。`CREATE_BREAKAWAY_FROM_JOB` で `OSError`（job が許さない）なら、それを外してもう一度。
  - `open_url` は `os.startfile`。
- [ ] **Step 3: 終了の理由を区別する**
  - `on_form_closing` でサインアウト・シャットダウン・タスクマネージャーと分かったら `controller.system_exit = True` も立てる。
  - `run()` の `finally` で、`controller.shutdown()` とサーバーの停止の**後**、mutex を閉じる**前**に `controller.final_install()`（setup は mutex が消えるのを待つので、閉じる前に起動しても問題ない）。
- [ ] **Step 4: WSL で壊していないことを確かめる** — Run: `python3 -m py_compile rotracker/app.py && python3 -m unittest discover -s tests` / Expected: OK（`app.py` の動きは Task 7 の Windows の手順で確かめる）
- [ ] **Step 5: Commit** — `git commit -m "feat: wire the updater, setup launch and setup mutex into the Windows app (#5)"`

---

### Task 7: インストーラ、ビルド、リリース、案内

**Files:**
- Create: `packaging/installer.iss`（UTF-8 BOM 付き）
- Modify: `scripts/build-windows.ps1`、`.github/workflows/build-windows.yml`、`packaging/release-notes.md`、`packaging/はじめに.txt`、`README.md`、`docs/windows-manual-checks.md`

- [ ] **Step 1: `packaging/installer.iss` を書く**
  - `[Setup]`: `AppId={{<新しい GUID>}`、`AppName=RO 相場トラッカー`、`AppVersion={#AppVersion}`、`AppPublisher=rurute`、`DefaultDirName={localappdata}\Programs\ROMarketTracker`、`PrivilegesRequired=lowest`、`DisableDirPage=yes`、`DisableProgramGroupPage=yes`、`DisableReadyPage=yes`、`DisableWelcomePage=yes`、`CloseApplications=no`、`AppMutex=Local\ROMarketTracker,Local\ROMarketTrackerFetch`、`UninstallDisplayIcon={app}\ROMarketTracker.exe`、`OutputBaseFilename=ROMarketTracker-setup-{#AppVersion}`、`SetupIconFile=icon.ico`、`WizardStyle=modern`。
  - `[Languages]`: `Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"`。
  - `[Messages]`: `SetupAppRunningError` と `UninstallAppRunningError` を Global Constraints の文言に。
  - `[InstallDelete]`: `Type: filesandordirs; Name: "{app}\_internal"`。
  - `[Files]`: `{#SourceDir}\*` を `{app}` へ（`recursesubdirs ignoreversion`）。
  - `[Icons]`: スタートメニュー（`{userprograms}`）とデスクトップ（`{userdesktop}`）に「RO 相場トラッカー」。
  - `[Run]`: `Filename: "{app}\ROMarketTracker.exe"; Description: "ROMarketTracker を開く"; Flags: postinstall nowait; Check: ShouldLaunch`。
  - `[UninstallRun]`: `Filename: "{app}\ROMarketTracker.exe"; Parameters: "unregister"; Flags: runhidden waituntilterminated; RunOnceId: "Unregister"`。
  - `[Code]`:
    - `CreateMutexW` / `CloseHandle` / `OpenMutexW` を `external '...@kernel32.dll stdcall'` で宣言。
    - `InitializeSetup`: `CreateMutexW(0, False, 'Local\ROMarketTrackerSetup')`。`DLLGetLastError = 183` なら（黙っての実行でなければ「更新の途中です。少し待ってからもう一度開いてください」を出し）False。その後、**`WizardSilent` のときだけ**、`Local\ROMarketTracker` と `Local\ROMarketTrackerFetch` が `OpenMutexW` で開けなくなるまで 500 ms ごと、最大 60 秒待つ。時間切れなら `Log` に書いて False。画面ありのときは待たない（その後の `AppMutex` が「動いています」を出す。spec 1）。
    - `CurStepChanged(ssPostInstall)`: setup の mutex を `CloseHandle`、`Succeeded := True`。
    - `ShouldLaunch: Boolean` = `(not WizardSilent) or Relaunch`（`Relaunch` は `ExpandConstant('{param:RELAUNCH|0}') = '1'`）。
    - `DeinitializeSetup`: mutex がまだ開いていれば閉じる。`(not Succeeded) and Relaunch` で、`ExpandConstant('{localappdata}\Programs\ROMarketTracker\ROMarketTracker.exe')`（入れ先は固定。`#define AppDir` で `DefaultDirName` と共有する。`InitializeSetup` が False のときはウィザードが無く `{app}` を展開できないため）があれば `Exec(..., '', '', SW_SHOWNORMAL, ewNoWait, ...)`。
    - `CurUninstallStepChanged(usPostUninstall)`: `DelTree(ExpandConstant('{localappdata}\ROMarketTracker\updates'), True, True, True)`。`not UninstallSilent` なら Global Constraints の問いを `MsgBox(..., mbConfirmation, MB_YESNO or MB_DEFBUTTON2)`、「はい」で `{localappdata}\ROMarketTracker` を `DelTree`。
- [ ] **Step 2: `build-windows.ps1` に段を足す**（zip の後）: 引数 `-Iscc ''`。空なら `${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe` → `$env:ProgramFiles\Inno Setup 6\ISCC.exe` の順に探し、無ければ throw。`& $Iscc "/DAppVersion=$Version" "/DSourceDir=$App" "/O$(Join-Path $Work 'dist')" packaging\installer.iss; Check-Exit 'ISCC'`。`packaging\icon.ico` は `.iss` からの相対で読む。出力の `ROMarketTracker-setup-$Version.exe` を zip と同じく `$Repo\dist\` へコピーして大きさを表示。
- [ ] **Step 3: ワークフロー**
  - Build の前に「Inno Setup」の段: `ISCC.exe` が上の場所に無ければ `choco install innosetup -y --no-progress --version <固定の版>`（版は実装のときに `choco search innosetup --exact --all-versions` で chocolatey にあるものを確かめて決める。runner には 6.7.1 が入っているので、ふだんはこの段は何もしない）。
  - `upload-artifact` の `path` を `dist/ROMarketTracker-*.zip` と `dist/ROMarketTracker-setup-*.exe` の 2 行に（名前は `ROMarketTracker-build`）。
  - GitHub Release の段: `$setup` も取り、`gh release create $tag $setup $zip ...`、既にあれば `gh release upload $tag $setup $zip --clobber`。
- [ ] **Step 4: 案内を書き直す**
  - `release-notes.md`: setup を勧める（入れ方、SmartScreen の「詳細情報」→「実行」、以後は自動で更新）。zip は「入れずに使いたい人向け（新しい版は知らせるだけで、自動では入れ替えない）」。
  - `はじめに.txt`（zip に入るもの）と README の「Windows アプリとして使う」: setup で入れる手順、アンインストール（Windows の「アプリ」から。データを消すか聞かれる）、更新（ヘッダーの「再起動して更新」、閉じたときにも入れ替わる）、zip から setup に移る手順（spec 7）、「困ったとき: 起動しなくなったら Release のページから setup を入れ直す（データは残る）」。README のビルドの節に setup と `ROTRACKER_UPDATE_URL` を足す。
  - `docs/windows-manual-checks.md` に「インストーラと更新（#5）」の節: 準備は `--update` 用の偽の Release（`python -m http.server` で `latest.json` と setup を出し、`ROTRACKER_UPDATE_URL=http://127.0.0.1:8000/latest.json` で起動。`digest` は `certutil -hashfile <setup> SHA256` から書く）。項目: 新しく入れる（管理者を聞かれない、ショートカット 2 つ、最後に開く）／上書きで入れる（データとモードがそのまま、`_internal` が新しい）／アプリを開いたまま画面ありで setup → 文言どおりの「動いています」／「再起動して更新」→ 進み具合の窓 → 新しい版で開き直す（⚙ の版）／ready のまま窓を閉じる・トレイの「終了」→ 次の起動が新しい版／ready のままサインアウト → 入れ替わらない／タスクスケジューラの取得の途中に「再起動して更新」→「取得の途中です…」／setup の最中にアプリを手で開く →「更新しています…」／setup を 2 つ開く →「更新の途中です…」／偽の Release の setup を壊す（digest 違い）→ ready にならない／入れ替えを失敗させる（setup の待ちの間にアプリを起こし続ける等）→ 古い版で開き直し、次の起動で失敗の表示／入れ替えの待ちの時間切れ（`InitializeSetup` が False）でも `DeinitializeSetup` が古い版を開き直すこと／アンインストール（タスクスケジューラのモードで）→ `schtasks /Query` と `reg query` に何も無い、データを消すかの問い（いいえ → 残る、`updates` は消える）／zip のアプリ → 「新しい版…［ダウンロードのページを開く］」でブラウザが開く／SmartScreen の出方を書き留める（setup を初めて開くとき、自動更新のとき）。
- [ ] **Step 5: Windows でビルドを通す**

Run: `git push -u origin feat/installer` の後、`gh workflow run build-windows.yml --ref feat/installer`、`gh run watch`。
Expected: テストとビルドが通り、成果物 `ROMarketTracker-build` に zip と setup の 2 つ。

- [ ] **Step 6: Commit**（Step 5 の前に）— `git commit -m "feat: Inno Setup installer, build and release of the setup (#5)"`

- [ ] **Step 7: Windows での手の確認**（ユーザーと）: `docs/windows-manual-checks.md` の「インストーラと更新」を通し、結果を PR の説明に書く。

---

## レビューの記録

- 1 回目（HEAD 8ac66a0、新しく起動した別の Claude のエージェント）: CHANGES_REQUESTED。D 3 件を直した: 「再起動して更新」の後に終了時の入れ替えでもう 1 本 setup が起動する（`_install_launched`）、`InitializeSetup` が False のとき `DeinitializeSetup` で `{app}` を展開できない（固定の入れ先を使う）、画面ありの実行でも 60 秒待つ（`WizardSilent` のときだけ待つ）。S 13 件のうち 11 件を入れた（`AppPaths` の property、`unregister` のログの場所、`url_allowed` と `update_source`、`checking` を同期で立てる、状態の lock、ダウンロードの `Accept`、`ignoreversion`、`Check-Exit 'ISCC'`、choco の版は実装時に確かめる、`launch` の失敗で `cancel_attempt`、`GET /api/update` のヘッダー（今の `GET /api/settings` が専用ヘッダー必須なので、それに合わせて必須にした））。入れなかったもの: 起動の直後に閉じたときの入れ替え（spec の範囲外。次の起動の 1 分後に `ready` になる）。H は無し。
