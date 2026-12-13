# Windows アプリ化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 今の WSL のツールを、zip で配れる Windows のアプリ（`ROMarketTracker.exe`）にする。アプリの窓でダッシュボードを開き、定期取得の動かし方（トレイ常駐／タスクスケジューラ／手動だけ）を選べるようにする。

**Architecture:** 取得・DB・計算はそのまま使う。足すものは 3 つ。
- **OS に依存しない層**: 置き場所、設定、登録の合わせ直し、定期取得のループ、アプリの制御。WSL の `unittest` で全部テストできる。
- **Windows だけの薄い層**: `app.py`。pywebview と pystray、名前付き mutex、ダイアログ。手で確かめる。
- **ビルドの仕組み**: PyInstaller の onedir と zip。

サーバーとの境目は、今の HTTP API に設定用の API を足す形にする。アプリの層からサーバーへは、`AppHooks` を通して関数を渡す。

**Tech Stack:**
- Python 3.12。標準ライブラリに加えて、.exe だけで pywebview（`gui='edgechromium'`）、pystray、Pillow、PyInstaller、tzdata を使う
- 画面は今の JS。Chart.js 4.6.3 は同梱する
- テストは `python3 -m unittest`・`node --test`、ブラウザの確認は playwright-cli
- ビルドは Windows の PowerShell

**Spec:** `docs/superpowers/specs/2026-12-13-windows-app-design.md`

## Global Constraints

- 取得・DB・計算の中身（`acquire` `api` `cards` `db` `items` `normalize` `schedule` `search` `slot` `aggregate.js`）は変えない。`fetch.py` には、ログを書く薄い関数を 1 つ足すだけ（Task 5）。
- 開発用の依存を増やさない。WSL の `python3 -m rotracker serve` と `fetch`、今のテストは、そのまま動くようにする。
- pywebview と pystray を import するのは `rotracker/app.py` だけにする。`ctypes.windll` を使うのも `app.py` と `registrations.py` の `OsBackend` だけ。
- 名前と値:
  - exe 名は `ROMarketTracker.exe`、zip 名は `ROMarketTracker-<版>.zip`（中身はフォルダ `ROMarketTracker\` 一つ）
  - タスク名は `RO market tracker`、スタートアップの値の名前は `ROMarketTracker`（`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`）、mutex は `Local\ROMarketTracker`
  - データの置き場所は `%LOCALAPPDATA%\ROMarketTracker\`（`market.db`・`logs\`・`settings.json`・`app.json`）
  - 版は `rotracker.__version__ = "0.1.0"`
- モードは `tray` / `scheduler` / `manual`。初回の既定は `tray`、`autostart` は `False`。
- 定期取得のループは、最初の回が 60 秒後、その後は前の回の開始から 3600 秒ごと。前の回が終わっていなければ、その回は見送る。
- タスクの XML: 1 時間ごとに繰り返す（`PT1H`）。`StartWhenAvailable=true`、`MultipleInstancesPolicy=IgnoreNew`、`ExecutionTimeLimit=PT30M`、`LogonType=InteractiveToken`、`RunLevel=LeastPrivilege`。実行するのは `<exe>`、引数は `fetch`。UTF-16 LE（BOM 付き）の一時ファイルに書き、`schtasks /Create /TN "RO market tracker" /XML <file> /F` で登録する。
- `schtasks` は `creationflags=subprocess.CREATE_NO_WINDOW` で呼び、終了コードと stderr を確かめる。
- .exe では `config.yaml` を取り込まない。PyYAML も同梱しない。
- 画面の文言（このとおりに使う）:
  - モードの見出しと説明
    - 「トレイ常駐」:「窓を閉じてもトレイに残り、1 時間ごとに取得します」
    - 「タスクスケジューラ」:「アプリを閉じていても、Windows が 1 時間ごとに取得します」
    - 「手動だけ」:「アプリを開いている間だけ、1 時間ごとに取得します」
  - 設定パネル: 「PC の起動時に開く」「データの場所を開く」、版の表示 `v0.1.0`
  - ヘッダー（`manual` のとき、灰色）:「定期取得: アプリを開いている間だけ」
  - ヒント: `scheduler` のときは「定期実行が 3 時間ごとのままかもしれません。設定で、タスクスケジューラを選び直してください」。開発（`fetch_mode` が `null`）のときは今の文言のまま
  - 切り替えの失敗: 「設定を変えられませんでした: {詳細}」
  - 古い登録が消せなかったとき: 「前の設定の登録を消せませんでした（次に開いたときにもう一度消します）: {詳細}」
  - トレイ: ツールチップ「RO 相場トラッカー」、メニュー「開く」（既定）・「今すぐ取得」・「終了」
  - 窓の題名: 「RO 相場トラッカー」
  - ダイアログ
    - zip の中から開いたとき: 「zip の中から開かれています。zip を「すべて展開」してから、展開したフォルダの ROMarketTracker.exe を開いてください。」
    - WebView2 が無いとき: 「画面の表示に必要な Microsoft Edge WebView2 ランタイムが見つかりません。https://developer.microsoft.com/microsoft-edge/webview2/ から入れてから、もう一度開いてください。」
    - 起動済みの相手に届かないとき: 「RO 相場トラッカーはすでに起動しています。タスクトレイを確かめてください。」
- テストは公式に接続しない。Windows の API も呼ばない（偽物の backend を使う）。

## Review Focus

1. **exe のパスに空白・日本語・`&` が入る**（例 `C:\Users\太郎\Downloads\R&O Tracker\ROMarketTracker.exe`）。タスクの XML は正しくエスケープし、スタートアップの値は `"<exe>" --minimized` と引用符で囲み、登録先の比較で一致と判定されること。テストは Task 3。
2. **`settings.json` が壊れている、知らないモードが入っている、キーが欠けている**。既定の値で起動し、壊れたファイルは `settings.json.bad` に退避すること。テストは Task 2。
3. **初回の起動で、WSL を呼ぶ古いタスク `RO market tracker` が残っている**。`tray`・`manual` では消え、`scheduler` では .exe を呼ぶものに置き換わること。テストは Task 3。
4. **取得の最中にモードを `scheduler` に切り替えた**。ループの停止が取得の終わりを待たずに戻り（画面が固まらない）、走っている回は最後まで終えること。テストは Task 4。
5. **前回が落ちて `app.json` が古いまま残っている**。mutex を取れた側は上書きして起動する。mutex を取れず、相手にも届かなければ「すでに起動しています」と出して終わること。テストは Task 6。

---

## File Structure

| ファイル | 役割 |
|---|---|
| `rotracker/__init__.py`（変更） | `__version__` |
| `rotracker/paths.py`（新規） | .exe か開発かで、置き場所を決める |
| `rotracker/logsetup.py`（新規、`cli.setup_logging` を移す） | 日付で切り替わるファイルのログ。stderr が無ければ付けない |
| `rotracker/config.py`（変更） | `import yaml` を関数の中へ |
| `rotracker/settings.py`（新規） | `settings.json` の読み書き（ロックと原子的な置き換え） |
| `rotracker/registrations.py`（新規） | タスクとスタートアップの登録の backend（OS と偽物）、合わせ直し、切り替え |
| `rotracker/jobloop.py`（新規） | アプリの中の定期取得のスレッド |
| `rotracker/fetch.py`（変更） | `run_job_logged`（cli の `fetch` と、ループの共用） |
| `rotracker/dashboard.py`（変更） | `fetch_mode` による表示の判定 |
| `rotracker/server.py`（変更） | Chart.js の配信、`AppHooks`、設定とアプリの API |
| `rotracker/appcore.py`（新規） | アプリの制御（起動、切り替え、閉じる・終了、`app.json`、zip の中からの起動の判定）。窓とトレイは差し替え可能な口で持つ |
| `rotracker/app.py`（新規） | Windows だけ。pywebview、pystray、mutex、ダイアログ |
| `rotracker/cli.py`（変更） | 引数なし・`--minimized` → アプリ。.exe での既定の置き場所と config の扱い |
| `rotracker/report_assets/chart.umd.min.js`（新規）、`index.html`・`report.js`・`report.css`（変更） | Chart.js の同梱、⚙ パネル、モードによる表示 |
| `tests/browser/serve_fixture.py`（変更） | `--mode` で偽の hooks を付ける |
| `packaging/`（新規） | `launcher.py`・`rotracker.spec`・`make_icon.py`・`version_info.py`・`はじめに.txt` |
| `requirements-windows.txt`、`scripts/build-windows.ps1`（新規）、`README.md`（変更） | |

---

### Task 1: 版、置き場所、ログ、yaml の遅延 import

**Files:**
- Modify: `rotracker/__init__.py`、`rotracker/config.py`、`rotracker/cli.py`
- Create: `rotracker/paths.py`、`rotracker/logsetup.py`
- Test: `tests/test_paths.py`、`tests/test_logsetup.py`

**Interfaces:**
- Produces:
  - `rotracker.__version__: str = "0.1.0"`
  - `paths.AppPaths`（frozen dataclass）: `data_dir: Path, db: Path, log_dir: Path, settings: Path, app_json: Path`
  - `paths.is_frozen() -> bool`: `getattr(sys, "frozen", False)`
  - `paths.app_paths(frozen: bool | None = None, env: Mapping[str, str] = os.environ) -> AppPaths`
    - frozen のとき: `data_dir = Path(env["LOCALAPPDATA"]) / "ROMarketTracker"`。その下に `market.db`、`logs`、`settings.json`、`app.json`
    - 開発のとき: `data_dir = Path("data")`、`db = data/market.db`、`log_dir = Path("logs")`、`settings = data/settings.json`、`app_json = data/app.json`
    - ディレクトリは作らない
  - `logsetup.setup_logging(log_dir: Path, today: Callable[[], str]) -> None`
    - 今の `cli.setup_logging` の置き換え。ファイルの handler は `DailyFileHandler`
    - `sys.stderr is None` のときは StreamHandler を付けない
  - `logsetup.DailyFileHandler(log_dir: Path, today: Callable[[], str])`（`logging.Handler`）
    - `emit` のたびに `today()` を見る。日付が変わっていたら、今のファイルを閉じて `log_dir/<today>.log` を開き直す
  - `config.load_config` は、関数の中で `import yaml` する

- [ ] **Step 1: 失敗するテストを書く**
  - `test_frozen_uses_localappdata`: `app_paths(True, {"LOCALAPPDATA": "C:/X"}).db == Path("C:/X/ROMarketTracker/market.db")`。`log_dir`・`settings`・`app_json` も同じ形
  - `test_dev_paths`: `app_paths(False, {}).db == Path("data/market.db")`、`log_dir == Path("logs")`
  - `test_daily_handler_rolls_over`: `today` を `"2026-12-13"` → `"2026-12-14"` と変え、2 行書く。2 つのファイルに 1 行ずつ入ること
  - `test_no_stream_handler_without_stderr`: `mock.patch("sys.stderr", None)` で `setup_logging`。handler が 1 つだけであること
  - `test_config_module_does_not_import_yaml`: `sys.modules` から `yaml` と `rotracker.config` を外し、`builtins.__import__` を差し替えて `yaml` の import を ImportError にする。その状態で `importlib.import_module("rotracker.config")` が通ること
- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_paths tests.test_logsetup -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: 実装する**。`cli.py` は `logsetup.setup_logging(args.log_dir, _today)` を呼ぶ形に変える（`_today` は関数のまま渡す）。
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v` / Expected: 全件 PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: version, app paths, daily log file, lazy yaml import"`

---

### Task 2: 設定（`settings.py`）

**Files:**
- Create: `rotracker/settings.py`
- Test: `tests/test_settings.py`

**Interfaces:**
- Produces:
  - `MODES = ("tray", "scheduler", "manual")`
  - `Settings`（frozen dataclass）: `mode: str = "tray"`、`autostart: bool = False`、`window_size: tuple[int, int] = (1280, 860)`
  - `SettingsStore(path: Path)`
    - `load() -> Settings`
      - ファイルが無ければ既定の値
      - JSON として読めない、mode が `MODES` に無い、型が違う → 既定の値で返し、ファイルを `settings.json.bad` に `os.replace` で退避して warning のログを書く
      - キーが欠けているだけなら、その項目だけ既定の値
    - `save(s: Settings) -> None`: `threading.Lock` の中で、`<path>.tmp` に書いて `os.replace`。親ディレクトリが無ければ作る
    - `update(**changes) -> Settings`: ロックの中で load → `dataclasses.replace` → save。新しい値を返す

- [ ] **Step 1: 失敗するテストを書く**
  - `test_defaults_when_missing`
  - `test_round_trip`
  - `test_corrupt_file_moved_to_bad`: 中身が `{not json`。`load()` が既定の値を返し、`settings.json.bad` ができること
  - `test_unknown_mode_falls_back`: `{"mode": "daemon"}` → `mode == "tray"`、`.bad` ができる
  - `test_missing_key_keeps_others`: `{"mode": "manual"}` → `mode == "manual"`、`autostart is False`
  - `test_concurrent_updates`: 2 つのスレッドで `update(window_size=...)` と `update(mode="manual")` を 50 回ずつ。最後に読めて、`mode == "manual"` であること
  - `test_no_tmp_left`
- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_settings -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: 実装する。**
- [ ] **Step 4: 通ることを確かめる** — 同じコマンド / Expected: PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: settings.json store"`

---

### Task 3: 登録（`registrations.py`）

**Files:**
- Create: `rotracker/registrations.py`
- Test: `tests/test_registrations.py`

**Interfaces:**
- Produces:
  - 定数: `TASK_NAME = "RO market tracker"`、`RUN_VALUE = "ROMarketTracker"`
  - `class RegistrationError(Exception)`
  - `task_xml(exe: str, start: datetime) -> str`
    - Global Constraints の設定でタスクの XML を作る
    - `<Command>` は exe、`<Arguments>` は `fetch`、`<StartBoundary>` は `start` の ISO
    - exe は `xml.sax.saxutils.escape` でエスケープする
  - `run_command(exe: str) -> str`: `f'"{exe}" --minimized'`
  - `Backend`（Protocol）。失敗したら、どのメソッドも `RegistrationError(詳細)` を投げる
    - `task_command() -> str | None`: 登録されているタスクの `<Command>`。無ければ None
    - `create_task(exe: str) -> None`
    - `delete_task() -> None`: 無くてもエラーにしない
    - `run_value() -> str | None`
    - `set_run(exe: str) -> None`
    - `delete_run() -> None`: 無くてもエラーにしない
  - `OsBackend`（Windows だけ）
    - `subprocess.run(["schtasks", ...], creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True)` で呼ぶ
    - `task_command` は `/Query /TN ... /XML` の出力を ElementTree で読む（名前空間は `http://schemas.microsoft.com/windows/2004/02/mit/task`）
    - 「見つからない」は、終了コード 1 の `/Query` を None と扱う
    - スタートアップは `winreg` で読み書きする
  - `FakeBackend`（テスト用。本体のモジュールに置く）
    - 属性 `task: str | None` と `run: str | None`
    - `fail: set[str]` に入れたメソッド名は `RegistrationError` を投げる
    - `calls: list[str]` に呼び出しを記録する
  - `Wanted`（frozen dataclass）: `task: bool, run: bool`
  - `wanted(mode: str, autostart: bool) -> Wanted`
    - tray → `(False, autostart)`
    - scheduler → `(True, False)`
    - manual → `(False, False)`
  - `same_exe(a: str, b: str) -> bool`: `os.path.normcase(os.path.normpath(...))` どうしで比べる
  - `reconcile(backend, mode: str, autostart: bool, exe: str) -> list[str]`
    - 要るのに無い、または別の exe を指していれば登録する（`task_command()` を `same_exe` で比べ、`run_value() == run_command(exe)` を見る）
    - 要らないのにあれば、何を指していても消す
    - 例外は投げない。失敗したものごとに、警告の文字列を返す
  - `SwitchResult`（frozen dataclass）: `ok: bool`、`error: str | None`、`warnings: list[str]`
  - `switch(backend, store: SettingsStore, mode: str, autostart: bool, exe: str) -> SwitchResult`
    - spec §6 の順で行う: (1) 新しいモードに要る登録 → (2) `store.update` → (3) 要らない登録を消す
    - (1)・(2) で失敗したら、(1) で足したものだけを取り消して `ok=False` を返す。`error` は「設定を変えられませんでした: {詳細}」
    - (3) で失敗したら `ok=True`。`warnings` に「前の設定の登録を消せませんでした（次に開いたときにもう一度消します）: {詳細}」を入れる
    - mode が `MODES` に無ければ `ValueError`

- [ ] **Step 1: 失敗するテストを書く**
  - `test_task_xml_escapes_and_settings`: exe が `C:\Users\太郎\R&O Tracker\ROMarketTracker.exe` のとき、XML を ElementTree で読み直す。`Command` が元の文字列に戻り、`Arguments == "fetch"`、`StartWhenAvailable == "true"`、`MultipleInstancesPolicy == "IgnoreNew"`、`ExecutionTimeLimit == "PT30M"`、`Interval == "PT1H"` であること
  - `test_run_command_quotes`
  - `test_wanted_table`: 3 つのモード × autostart の全組み合わせ
  - `test_reconcile_replaces_wsl_task_in_scheduler`: `task="wsl.exe"` → `create_task(exe)` が呼ばれる
  - `test_reconcile_removes_wsl_task_in_tray`: `task="wsl.exe"` → `delete_task`、`task is None`
  - `test_reconcile_fixes_moved_exe_run_value`: tray と autostart。`run` が別のパスを指している → 新しい `run_command(exe)` になる
  - `test_reconcile_noop_when_matching`: `calls` に書き込みが無い
  - `test_reconcile_reports_failure`: `fail={"delete_task"}` → 警告 1 件。例外は出ない
  - `test_same_exe_case_and_slashes`: `C:/A/b.exe` と `c:\a\B.EXE` は一致（Windows 以外では normcase が効かない。そのため `same_exe` の中で `.lower()` と `/`→`\` の置き換えを明示する）
  - `test_switch_order`: tray → scheduler。`calls` が `create_task` → (store に書く) → `delete_run` の順。store の mode が `scheduler` になる
  - `test_switch_rolls_back_when_store_fails`: `store.update` が OSError を投げるようにする → `delete_task` で取り消され、`ok False`、mode は前のまま
  - `test_switch_cleanup_failure_is_warning`: `fail={"delete_task"}` で scheduler → manual → `ok True`、警告 1 件、mode が `manual`
- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_registrations -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: 実装する**。`OsBackend` は Windows で Task 9 の手順で確かめる。ここでは import できることだけ確かめる（`winreg` は関数の中で import する）。
- [ ] **Step 4: 通ることを確かめる** — 同じコマンド / Expected: PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: task and startup registrations with reconcile and switch"`

---

### Task 4: 定期取得のループ（`jobloop.py`）と `run_job_logged`

**Files:**
- Create: `rotracker/jobloop.py`
- Modify: `rotracker/fetch.py`、`rotracker/cli.py`
- Test: `tests/test_jobloop.py`、`tests/test_fetch.py`

**Interfaces:**
- Produces:
  - `fetch.run_job_logged(db_path: Path, *, get, sleep, now, slot_kwargs=None) -> int`
    - 今の `cli._cmd_fetch` から、config の取り込みを除いた本体を移す（connect → `run_job` → `cards:` と `fetch done:` のログ → 終了コード）
    - `cli._cmd_fetch` は、取り込みの後でこれを呼ぶ
  - `JobLoop(run_once: Callable[[], object], *, first_delay: float = 60.0, interval: float = 3600.0)`
    - `start()`: daemon スレッドを始める。すでに動いていれば何もしない
    - `stop()`: 待たずに戻る。走っている回は最後まで終える。次の回は始めない
    - `run_now() -> bool`: 走っていなければ、すぐに 1 回走らせて True。走っていれば False
    - `running: bool`
    - 回の開始の間隔は、前の回の開始から `interval` 秒。前の回が終わっていなければ見送る
    - `run_once` の例外はログに書いて続ける
    - 待ちは `threading.Event.wait` で行い、`stop` で起こす

- [ ] **Step 1: 失敗するテストを書く**
  - `test_first_run_after_delay_then_interval`: `first_delay=0.05, interval=0.1`、0.35 秒で止める。回数が 3〜4
  - `test_stop_returns_while_run_blocked`: `run_once` が Event を待って止まっている状態で `stop()` が 0.1 秒以内に戻る。Event を放すと、その回は終わる。その後は増えない
  - `test_run_now_skips_when_running`
  - `test_exception_does_not_kill_loop`
  - `test_fetch.py` に `test_run_job_logged_exit_codes`: 今の `_cmd_fetch` のテストと同じ fixture で、成功 0・失敗 1
- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_jobloop tests.test_fetch -v` / Expected: 新しいテストが FAIL。
- [ ] **Step 3: 実装する。**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v` / Expected: 全件 PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: in-app job loop and shared run_job_logged"`

---

### Task 5: ダッシュボードとサーバー（`fetch_mode`、`AppHooks`、Chart.js の同梱）

**Files:**
- Modify: `rotracker/dashboard.py`、`rotracker/server.py`、`rotracker/report_assets/index.html`
- Create: `rotracker/report_assets/chart.umd.min.js`
- Test: `tests/test_dashboard.py`、`tests/test_server.py`

**Interfaces:**
- Consumes: `rotracker.__version__`
- Produces:
  - `item_payload(conn, item_id, now, fetch_mode: str | None = None)`
    - `fetch_mode == "manual"` のときは `overdue = False` として `item_alert` に渡す。応答の `overdue` も False
  - `build_dashboard(conn, now, fetch_mode: str | None = None)`
    - 応答に `"fetch_mode": fetch_mode` を足す
    - `manual` では `job_stale` を False にする
    - `schedule_hint` は、`fetch_mode in (None, "scheduler")` のときだけ判定する。ほかのモードでは False
  - `server.AppHooks`（dataclass）
    - `fetch_mode: Callable[[], str]`
    - `get_settings: Callable[[], dict]`: `{"mode", "autostart", "data_dir", "warnings"}`
    - `set_settings: Callable[[str, bool], dict]`: `{"ok", "error", "warnings"}`
    - `show: Callable[[], None]`
    - `open_data_dir: Callable[[], None]`
  - `make_server(..., hooks: AppHooks | None = None)`
  - ルート
    - `GET /assets/chart.umd.min.js`
    - `GET /api/settings`（専用ヘッダー必須）
      - hooks があれば `{"available": true, "version", **get_settings()}`
      - 無ければ `{"available": false, "version"}`
    - `POST /api/settings`（専用ヘッダー必須）
      - 本文は `{"mode": str, "autostart": bool}`（今の `_add_body` と同じ長さと形の検査を、共通の `_json_body()` に切り出して使う）
      - mode が `MODES` に無い、autostart が bool でない → 400
      - hooks が無い → 404
      - `set_settings` の結果が `ok` なら 200、そうでなければ 502。どちらも本文は結果の dict
    - `POST /api/app/show`、`POST /api/app/open-data-dir`（専用ヘッダー必須）
      - hooks があれば呼んで `{"available": true}`
      - 無ければ `{"available": false}`（200）
  - `/api/dashboard` と `_attempt_and_reply` は、`hooks.fetch_mode()`（hooks が無ければ None）を渡す

- [ ] **Step 1: Chart.js を同梱する**
  - 今の CDN の URL `https://cdn.jsdelivr.net/npm/chart.js@4.6.3` から取得する
  - `openssl dgst -sha384 -binary | base64` の結果が、今の `integrity` の値 `15+MaZPOQzB6LgzespevqKOM2SRE6r5627BhWsFOtm0OQQS0adbw35Gsmt3mxPVE` と一致することを確かめる。一致しなければ止めて報告する
  - 一致したら `rotracker/report_assets/chart.umd.min.js` として保存する
  - `index.html` の `<script>` は `<script src="/assets/chart.umd.min.js"></script>` にする
- [ ] **Step 2: 失敗するテストを書く**
  - `test_dashboard.py`
    - `test_manual_suppresses_stale_and_overdue`: 今の `test_overdue_and_alert_fields` と同じ状況で `fetch_mode="manual"`。`overdue False`、`alert False`、`job_stale False`。取得の失敗（`last_attempt_ok=0`）による `alert` は True のまま
    - `test_schedule_hint_only_scheduler_or_dev`: 3 時間おきの `job_runs` で、`None` と `scheduler` は True、`tray` と `manual` は False
    - `test_fetch_mode_in_payload`
  - `test_server.py`
    - `test_chart_js_served`
    - `test_settings_unavailable_without_hooks`: `{"available": False, "version": rotracker.__version__}`
    - `test_settings_requires_header`: 403
    - `test_settings_post_calls_hook`: 偽の hooks。200、hook が `("scheduler", False)` で呼ばれる
    - `test_settings_post_bad_mode`: 400
    - `test_settings_post_failure_502`
    - `test_app_show_and_open_dir_call_hooks`
    - `test_dashboard_passes_fetch_mode`: hooks の `fetch_mode` が `manual` → 応答の `fetch_mode == "manual"`
- [ ] **Step 3: 失敗を確かめる** — Run: `python3 -m unittest tests.test_dashboard tests.test_server -v` / Expected: 新しいテストが FAIL。
- [ ] **Step 4: 実装する。**
- [ ] **Step 5: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v && node --test tests/js/` / Expected: 全件 PASS。
- [ ] **Step 6: Commit** — `git commit -m "feat: fetch_mode in dashboard, settings and app API, bundled Chart.js"`

---

### Task 6: アプリの制御（`appcore.py`）

**Files:**
- Create: `rotracker/appcore.py`
- Test: `tests/test_appcore.py`

**Interfaces:**
- Consumes:
  - `SettingsStore`、`Settings`、`MODES`（Task 2）
  - `Backend`、`reconcile`、`switch`（Task 3）
  - `JobLoop`（Task 4）
  - `AppHooks`（Task 5）
  - `AppPaths`（Task 1）
- Produces:
  - `WindowPort`（Protocol）: `show()`、`hide()`、`destroy()`
  - `TrayPort`（Protocol）: `start()`、`stop()`
    - 実体は `app.py` が渡す工場 `make_tray: Callable[[], TrayPort]`。止めた tray は使い回さず、毎回 `make_tray()` で作り直す
  - `AppController(paths: AppPaths, store: SettingsStore, backend: Backend, exe: str, loop: JobLoop, make_tray: Callable[[], TrayPort], open_dir: Callable[[Path], None])`
    - 属性 `window: WindowPort | None`。窓を作った後に `app.py` が入れる
    - `startup(minimized: bool) -> bool`
      1. `reconcile` を走らせ、警告を `self.warnings` に保つ
      2. mode が `tray` でなければ `minimized = False`
      3. mode が `tray` か `manual` なら `loop.start()`
      4. mode が `tray` なら tray を作って `start()`
      5. 窓を見せるかどうか（`not minimized`）を返す
    - `hooks() -> AppHooks`
      - `set_settings` は `switch` を呼ぶ。`ok` なら、動いている状態に反映する
        - ループ: tray か manual で start、scheduler で stop
        - tray: 入るときに作って start、出るときに stop して捨てる
      - `get_settings` は `self.warnings` と、`switch` の警告を合わせて返す
      - `show` は `window.show()`
      - `open_data_dir` は `open_dir(paths.data_dir)`
    - `on_closing() -> bool`（True なら閉じるのを取り消す）
      - 窓の大きさの保存は `app.py` の側で行う
      - mode が `tray` で `self.quitting` が False なら、`window.hide()` して True
      - そうでなければ False
    - `quit()`: `self.quitting = True` → `window.destroy()`
    - `shutdown()`: `loop.stop()`、tray があれば `stop()`、`app.json` を消す（無くてもよい）
  - `write_app_json(path: Path, port: int, pid: int) -> None`（原子的な置き換え）
  - `read_app_json(path: Path) -> dict | None`: 壊れていれば None
  - `notify_existing(path: Path, post: Callable[[int], bool]) -> bool`
    - app.json を読み、`post(port)` を呼ぶ
    - 読めない、または `post` が False か例外なら False
    - 本物の `post` は `app.py` にあり、`http.client` で `POST /api/app/show` に `X-RO-Tracker: 1` を付け、2 秒で打ち切る
  - `launched_from_temp(exe: str, env: Mapping[str, str]) -> bool`
    - exe が `env["TEMP"]` か `env["TMP"]` の下にあれば True
    - 比べるときは小文字に揃え、区切りを `\` に揃える

- [ ] **Step 1: 失敗するテストを書く**（偽の window・tray・loop・`FakeBackend` を使う）
  - `test_startup_tray_minimized_hides_window_and_starts_tray_and_loop`
  - `test_startup_manual_ignores_minimized`: True が返り、loop が start し、tray は無い
  - `test_startup_scheduler_no_loop`
  - `test_startup_reconcile_warning_kept`
  - `test_switch_tray_to_scheduler_stops_tray_and_loop`
  - `test_switch_scheduler_to_tray_creates_new_tray`: `make_tray` の呼び出しが 2 回目になる（tray → scheduler → tray の往復で、作り直していること）
  - `test_switch_failure_keeps_runtime`: backend が失敗 → loop と tray の状態が変わらない
  - `test_on_closing_tray_hides_and_cancels`、`test_on_closing_after_quit_allows`、`test_on_closing_manual_allows`
  - `test_shutdown_removes_app_json`
  - `test_notify_existing_stale_file`: app.json はあるが `post` が False → False
  - `test_notify_existing_missing_file`、`test_notify_existing_ok`
  - `test_launched_from_temp`: `C:\Users\a\AppData\Local\Temp\Rar$EX01\ROMarketTracker.exe` と `TEMP=C:\Users\a\AppData\Local\Temp` で True。Downloads の下なら False
- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_appcore -v` / Expected: ImportError で FAIL。
- [ ] **Step 3: 実装する。**
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v` / Expected: 全件 PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: app controller (startup, mode switch, close and quit)"`

---

### Task 7: 画面（⚙ パネルとモードによる表示）

**Files:**
- Modify: `rotracker/report_assets/report.js`、`rotracker/report_assets/report.css`
- Modify: `tests/browser/serve_fixture.py`（`--mode tray|scheduler|manual` を受け、偽の `AppHooks` を付ける。`set_settings` は受けた値を覚えて ok を返す。`--fail-switch` を付けると失敗を返す）

**Interfaces:**
- Consumes: Task 5 の API と `fetch_mode`
- Produces: 画面だけ

- [ ] **Step 1: 実装する**
  - ヘッダーの最後に ⚙ ボタン（`title="設定"`）を置く。押すとパネルの開閉が切り替わる。パネルを開くたびに `GET /api/settings` を読む
  - `available` が false のときは、版だけを出す
  - `available` が true のとき
    - 3 つのラジオに、Global Constraints の見出しと説明を付ける
    - 「PC の起動時に開く」のチェック（`tray` 以外では無効にする）
    - 「データの場所を開く」のボタン（`POST /api/app/open-data-dir`）
    - 版の表示
    - `warnings` は黄で出す
  - ラジオやチェックを変えたら、すぐに `POST /api/settings` を送る。送っている間は入力を無効にする
    - 502 のときは本文の `error` を赤で出し、選択を前の値に戻す
    - 成功したら `/api/dashboard` を読み直す
  - `renderTop` を変える
    - `data.fetch_mode === "manual"` のとき、`job_stale` の赤の代わりに、灰色（muted）の「定期取得: アプリを開いている間だけ」を出す
    - `schedule_hint` の文言は、`fetch_mode === "scheduler"` なら新しい文言、`null` なら今の `T.scheduleHint` のまま
  - `report.js` の冒頭のコメントの「Chart.js (CDN)」を「Chart.js (bundled)」に直す
- [ ] **Step 2: ブラウザで確かめる**（playwright-cli）
  - `python3 tests/browser/serve_fixture.py --port 8799 --mode tray` を開き、次を確かめる
    - ⚙ でパネルが開き、トレイ常駐が選ばれている
    - タスクスケジューラに変えると選択が保たれる
    - 手動だけに変えると「PC の起動時に開く」が無効になる
  - `--mode manual` では、ヘッダーに灰色の「定期取得: アプリを開いている間だけ」が出て、赤が出ない
  - `--fail-switch` では赤のエラーが出て、選択が戻る
  - mode を付けずに起動すると、パネルは版だけで、今の表示と変わらない
  - スクリーンショットを撮る
  - ネットワークのログに、cdn.jsdelivr.net への要求が無いことを確かめる
- [ ] **Step 3: テストを通す** — Run: `python3 -m unittest discover -s tests -v && node --test tests/js/` / Expected: 全件 PASS。
- [ ] **Step 4: Commit** — `git commit -m "feat: settings panel and fetch-mode aware header"`

---

### Task 8: Windows の層（`app.py`）と cli の入り口

**Files:**
- Create: `rotracker/app.py`
- Modify: `rotracker/cli.py`
- Test: `tests/test_cli.py`（新規）

**Interfaces:**
- Consumes: Task 1〜6 のすべて
- Produces:
  - `app.run(minimized: bool, paths: AppPaths) -> int`（Windows だけ）。流れは次のとおり
    1. `launched_from_temp(sys.executable, os.environ)` → ダイアログ（`ctypes.windll.user32.MessageBoxW`、題名「RO 相場トラッカー」）を出して 1 を返す
    2. `CreateMutexW(None, False, "Local\\ROMarketTracker")` の後、`GetLastError() == 183` なら、`notify_existing` で相手の窓を前に出させて 0 を返す。届かなければ「すでに起動しています」のダイアログを出して 1 を返す
    3. `paths.data_dir.mkdir(parents=True, exist_ok=True)` → `AppController` を作る（`OsBackend()`、`exe=sys.executable`、`open_dir=os.startfile`）
       - JobLoop の `run_once` は `run_job_logged(paths.db, get=http_get, sleep=time.sleep, now=now_jst)`
       - `make_tray` は pystray の `Icon`。名前は `ROMarketTracker`、画像は同梱の `icon.ico`、ツールチップとメニューは Global Constraints のとおり
       - メニューの動作: 「開く」は `window.show()`。「今すぐ取得」は `loop.run_now()`。「終了」は `controller.quit()`
       - tray の `start` は `run_detached()`
    4. `show = controller.startup(minimized)`
    5. `make_server(paths.db, 0, hooks=controller.hooks())` を daemon スレッドで `serve_forever` する → `write_app_json(paths.app_json, port, os.getpid())`
    6. `webview.create_window("RO 相場トラッカー", f"http://127.0.0.1:{port}/", width, height, hidden=not show)`（大きさは `settings.window_size`）
       - `events.closing` に、大きさの保存（`store.update(window_size=(w.width, w.height))`）と `controller.on_closing()` を合わせた関数を付ける。戻り値が True なら閉じるのを取り消す（pywebview の closing のハンドラが False を返すと、閉じるのが取り消される。版ごとの書き方は、実装するときに pywebview の文書で確かめる）
       - `controller.window` に、`show`（`window.show()` と `window.restore()`）・`hide`・`destroy` を包んだ口を入れる
    7. `webview.start(gui="edgechromium")` を try で囲む。例外が出たらログを書き、WebView2 のダイアログを出して 1 を返す
    8. 最後に `finally` で `controller.shutdown()`、`server.shutdown()`、mutex の `CloseHandle`
  - `cli`
    - サブコマンドは必須でなくする。引数なし、または `--minimized` だけなら、アプリとして起動する
    - アプリとしての起動のとき
      - Windows 以外なら「アプリは Windows だけで動きます。開発では serve を使ってください」を stderr に出して 2 を返す
      - Windows なら `logsetup.setup_logging(paths.log_dir, _today)` の後、`from rotracker.app import run` を関数の中で import して呼ぶ
    - `fetch` と `serve` の `--db` と `--log-dir` の既定は、`paths.app_paths()` から取る
    - `is_frozen()` のときは `_import_config` を呼ばない（`fetch` と `serve` のどちらでも）

- [ ] **Step 1: 失敗するテストを書く**（`tests/test_cli.py`）
  - `test_no_args_off_windows_returns_2`: `mock.patch("sys.platform", "linux")`
  - `test_no_args_on_windows_calls_app_run`: `sys.platform` を `"win32"` にし、`sys.modules["rotracker.app"]` を `run` を持つ偽物に差し替える。`run(False, ...)` が呼ばれる
  - `test_minimized_flag_passed`
  - `test_frozen_fetch_skips_config`: `mock.patch("sys.frozen", True, create=True)` と、壊れた `config.yaml` のある作業ディレクトリで `main(["fetch", "--db", tmp, "--log-dir", tmp2], _get=FixtureGet(), ...)`。終了コードが 2 にならないこと
  - `test_dev_defaults_unchanged`: 非 frozen の parser の既定が `data/market.db` と `logs`
- [ ] **Step 2: 失敗を確かめる** — Run: `python3 -m unittest tests.test_cli -v` / Expected: FAIL。
- [ ] **Step 3: 実装する**。`app.py` は WSL では import しない（テストでも import しない）。構文の確認は `python3 -m py_compile rotracker/app.py` で行う。
- [ ] **Step 4: 通ることを確かめる** — Run: `python3 -m unittest discover -s tests -v && python3 -m py_compile rotracker/app.py` / Expected: 全件 PASS。
- [ ] **Step 5: Commit** — `git commit -m "feat: Windows app shell (pywebview, pystray, mutex) and CLI entry"`

---

### Task 9: ビルドと配布物、Windows での確認、README

**Files:**
- Create
  - `requirements-windows.txt`
  - `scripts/build-windows.ps1`
  - `packaging/launcher.py`: `from rotracker.cli import main; raise SystemExit(main())`
  - `packaging/rotracker.spec`
  - `packaging/make_icon.py`: Pillow で 256/48/32/16 px の仮のアイコン `packaging/icon.ico` を作る。濃い青の地に白い「RO」
  - `packaging/version_info.py`: `__version__` から PyInstaller の版情報ファイルを作る
  - `packaging/はじめに.txt`
- Modify: `README.md`

**Interfaces:**
- Consumes: すべて
- Produces: `dist\ROMarketTracker-0.1.0.zip`

- [ ] **Step 1: Windows に Python を入れる（手で、1 回だけ）**
  - python.org から Windows 用の Python 3.12（64 bit）を入れる。「Add python.exe to PATH」は付けない
  - `py -3.12 --version` が `Python 3.12.x` を返すことを確かめる
  - 手順を README の「ビルド」の節に書く
- [ ] **Step 2: `requirements-windows.txt` を書く**
  - 内容: `pywebview`、`pystray`、`Pillow`、`pyinstaller`、`tzdata`
  - 1 回入れた後に `pip freeze` の版で `==` に固定する
- [ ] **Step 3: `packaging/rotracker.spec` を書く**
  - entry は `launcher.py`、onedir、`console=False`、`name="ROMarketTracker"`
  - `icon="icon.ico"`、`version=` に生成した版情報
  - `datas`: `rotracker/report_assets/*`、`icon.ico`（`app.py` は `sys._MEIPASS` の下から読む）
  - `excludes=["yaml"]`
  - `hiddenimports` は `tzdata` と pystray の win32 backend（`pystray._win32`）
- [ ] **Step 4: `scripts/build-windows.ps1` を書く**。流れは次のとおり
  1. リポジトリを `$env:TEMP\rotracker-build` へ `robocopy` でコピーする。WSL のパスから直接ビルドすると遅く、壊れることがあるため
  2. `py -3.12 -m venv .venv`、`pip install -r requirements-windows.txt`
  3. `python packaging/make_icon.py`、`python packaging/version_info.py`
  4. `pyinstaller packaging/rotracker.spec --noconfirm`
  5. `dist\ROMarketTracker\` に `はじめに.txt` をコピーする
  6. `Compress-Archive` で `dist\ROMarketTracker-<版>.zip` を作る（版は `python -c "import rotracker; print(rotracker.__version__)"` で取る）
  7. zip をリポジトリの `dist\` にコピーする（`dist/` は `.gitignore` に足す）
  - WSL からは `powershell.exe -ExecutionPolicy Bypass -File scripts/build-windows.ps1` で呼ぶ
- [ ] **Step 5: `はじめに.txt` を書く**。冒頭は「必ず zip を右クリック →「すべて展開」してから開いてください。「Failed to load Python DLL」と出たら、展開せずに開いています。」。次の内容も書く
  - SmartScreen の「詳細情報」→「実行」
  - 3 つのモードの説明
  - 使うのをやめるとき（設定で「手動だけ」にしてから、トレイの「終了」→ フォルダを消す。データは `%LOCALAPPDATA%\ROMarketTracker` に残るので、要らなければそれも消す）
  - 新しい版に入れ替えるとき（古いフォルダを消して、新しい zip を展開する。データは残る）
  - Discord に貼る案内文の例
- [ ] **Step 6: README を書き換える**
  - 冒頭に「Windows アプリとして使う」（zip の展開、モード、データの場所）
  - 「ビルド」（Step 1・4）
  - 「今の WSL の DB の引き継ぎ」（spec §4 の手順 1〜4 をそのまま書く。`python3 -c` の行も含める）
  - 今の WSL の使い方は「開発」の節にまとめ、`register-task.ps1` と `open-dashboard.ps1` は開発用だと書く。.exe を開くと WSL のタスクは消える、と書く
  - 「必要なもの」から CDN の行を消す
- [ ] **Step 7: ビルドして、Windows で手で確かめる**（結果を PR の説明に書く）
  1. `build-windows.ps1` が zip を作る。大きさを記録する
  2. zip を展開せずに中の exe を開く → ダイアログか「Failed to load Python DLL」で止まる。どちらが出たかを記録する
  3. 展開して開く → 窓が出る。グラフが出る。⚙ の版が `v0.1.0`。エクスプローラーのプロパティの「詳細」に版が出る
  4. 検索して 1 つ追加する → 取得されてグラフが出る
  5. 窓を閉じる → トレイに残る。トレイの「開く」で戻る。exe をもう一度ダブルクリックしても、2 つ目は起動せず、既存の窓が前に出る
  6. 「PC の起動時に開く」をオンにする → `reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v ROMarketTracker` に `"<exe>" --minimized` が入っている。サインインし直すとトレイだけが出る
  7. タスクスケジューラに切り替える → `schtasks /Query /TN "RO market tracker" /XML` の `Command` が exe を指している。Run の値は消えている。トレイが消える。窓を閉じるとアプリが終わる。`schtasks /Run /TN "RO market tracker"` を実行すると、コンソールの窓が出ずにログに `fetch done` が出る
  8. 手動だけに切り替える → タスクも Run の値も無い。ヘッダーが灰色の表示になる
  9. フォルダを別の場所に移して開く → タスクの登録先が新しい場所に直る（タスクスケジューラのとき）
  10. 開くときに、コンソールの窓が一瞬でも出ないこと
  11. 引き継ぎ: README の手順で WSL の DB をコピーする → 今のアイテムと履歴が出る。WSL のタスクは消えている（または .exe のものに置き換わっている）
  12. 2〜3 時間トレイ常駐で置く → ログに毎時の `fetch done` が出る
- [ ] **Step 8: Commit** — `git commit -m "build: PyInstaller packaging, build script, README for the Windows app"`
