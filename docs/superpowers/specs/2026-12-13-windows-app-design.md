# RO 相場トラッカー 拡張: Windows アプリ化 設計

日付: 2026-12-13

前提の設計: `2026-12-13-ro-market-tracker-design.md`、`2026-12-13-trend-and-card-adjust-design.md`、`2026-12-13-dashboard-design.md`、`2026-12-13-local-search-design.md`。この文書に書いていないことは、それらの決まりをそのまま引き継ぐ。取得・間隔・順番札・計算・画面の中身は変えない。

## 目的と理由

今は WSL の Python でサーバーと取得を動かし、Windows のタスクスケジューラから `wsl.exe` を呼んでいる。自分の PC でしか動かない。

これを **Windows の .exe（ダブルクリックで開くアプリ）** にして、**友人数人に Discord で zip を配れる**ようにしたい。友人は WSL も Python も持っていない前提。

将来、Electron や Tauri で作り直すかもしれない（ユーザー談）。そのため画面と Python のやり取りは今の HTTP API に閉じたままにし、Python 側の「窓・トレイ」の層は薄く、差し替えやすく作る。

## ゴール／非ゴール／アンチゴール

- ゴール
  - zip を展開して `ROMarketTracker.exe` をダブルクリックすると、アプリの窓にダッシュボードが出る。Python・WSL・ブラウザの操作は要らない。
  - 定期取得の動かし方（常駐の仕方）を、アプリの中で選べる: **トレイ常駐**／**タスクスケジューラ**／**手動だけ**（ユーザーの希望）。
  - Chart.js を同梱し、グラフの表示にインターネットの CDN を使わない（公式ツールへの取得にはネットが要る）。
  - 自分の今の WSL の DB を、アプリに引き継げる。
  - アプリの版（バージョン）を画面で見られる（次の回の「更新の確認」の下準備）。
  - WSL での開発（`python3 -m rotracker serve` / `fetch`、今のテスト）はそのまま動く。
- 非ゴール（**次の回**にやる。ユーザーの決定）
  - インストーラ、アンインストーラ。
  - 更新の確認（check for update）と、新しい版の取得。
  - コード署名（**やらない**。ユーザーの決定）。
  - macOS・Linux 向けの配布。
  - Electron / Tauri への移行。
- アンチゴール
  - 友人の PC に、外す手段の無い登録（スケジューラのタスク、スタートアップ）が残ること。
  - 1 台の PC で取得が二重に走り、公式への問い合わせが増えること（順番札と間隔の決まりは引き継ぐ）。
  - 「手動だけ」を選んだ人の画面が、取得が止まっているとして常に赤くなること。
  - 取得が止まっている、または取りこぼしているのに気づけないこと（引き継ぎ）。

## 方式（Approaches）

| 案 | 内容 | トレードオフ |
|---|---|---|
| **A. アプリの窓（pywebview + PyInstaller）（採用）** | WebView2 の窓にダッシュボードを出す。トレイは pystray | 普通のアプリに見える。今の HTML/JS をそのまま使える。依存が増え、配布物は数十 MB |
| B. 窓なし、トレイからブラウザを開く | 今の作りに近い。依存は pystray だけ | 「裏で動くサーバー」に見え、タブを閉じた後の開き方で迷わせる |
| C. Electron / Tauri で作り直す | | Python の部分を全部書き直すことになり、今は得るものがない（将来の選択肢として残す） |

ユーザーは A を選んだ。

## 決まっていること

### 1. 配布物

- PyInstaller の **onedir**（フォルダ）形式で作り、フォルダごと zip にする（`ROMarketTracker-<版>.zip`）。onefile は使わない: 起動が遅く、署名なしだと Defender の誤検知が起きやすいため。※ Claude の判断。
- 中の .exe は 1 本、**コンソールなし**（windowed）。サブコマンドで役割を変える:
  - 引数なし: アプリ（窓とサーバー、モードによってはトレイ）。
  - `fetch`: 1 回分の取得をして終わる（タスクスケジューラから呼ぶ）。窓は出ない。
- 配り方: zip は Google Drive などに置き、そのリンクを Discord に貼る（ユーザーの決定。Discord の無料のアップロード上限 10 MB を超えるため）。
- zip の中から直接 .exe を開いた（パスが `%TEMP%` の下）ときは、「zip を展開してから開いてください」とダイアログを出して終わる（一時フォルダを登録させないため）。ただしこれは届く範囲だけの守り: 展開ツールによっては .exe だけが一時フォルダにコピーされ、Python が動く前に PyInstaller の「Failed to load Python DLL」で止まる。そのため `はじめに.txt` の冒頭と Discord に貼る案内文に「必ず『すべて展開』してから開く。Failed to load Python DLL と出たら展開していない」と書く。
- .exe に Windows の版情報（プロパティの「詳細」に出るもの）を `__version__` から入れる（次の回の更新の確認で使う）。
- 署名はしない。初回は SmartScreen の「PC を保護しました」→「詳細情報」→「実行」が要る。これを配布物に同梱する `はじめに.txt` に書く。
- 同梱するもの: Python 本体、`tzdata`（Windows には `zoneinfo` 用のデータが無いため。無いと `Asia/Tokyo` が読めずに落ちる）、`report_assets`、Chart.js（`chart.umd.min.js`、版は今の 4.6.3 に固定）、アイコン。
- `config.yaml` の取り込みは、.exe ではアプリも `fetch` も**行わない**（`_import_config` を呼ばない。タスクスケジューラの作業フォルダは System32 なので、相対パスの既定を読ませない）。WSL の開発用には残す。`config.py` の `import yaml` は関数の中へ移し（遅延 import）、PyYAML は .exe に同梱しない。
- WebView2 ランタイムは Windows 10/11 にほぼ入っている前提。無いときは pywebview の起動エラーを捕まえ、「WebView2 ランタイムを入れてください」と配布元の URL を出すダイアログを出して終わる。※ Claude の判断。

### 2. ビルド

- PyInstaller は WSL から Windows 用の .exe を作れないので、**Windows 側の Python 3.12** でビルドする（今の PC には未導入。計画に導入手順を書く）。
- ビルドは PowerShell の `scripts/build-windows.ps1` 1 本で: venv を作る → 依存（`requirements-windows.txt` に版を固定）を入れる → PyInstaller → zip。WSL からは `powershell.exe -File scripts/build-windows.ps1` で呼べる。
- 版は `rotracker/__init__.py` の `__version__` を唯一の元にする（例 `0.1.0`）。zip 名と画面の表示はここから取る。

### 3. データの置き場所

- .exe のときは `%LOCALAPPDATA%\ROMarketTracker\` に置く: `market.db`、`logs\`、`settings.json`。
- WSL の開発（`python -m rotracker`）は今のまま `data/market.db`・`logs/`。
- `--db` / `--log-dir` は .exe でも効く（テストと調査用）。
- zip を別の場所に展開し直しても（次の版に入れ替えても）、データは残る。

### 4. 今の DB の引き継ぎ（自分用）

- 手順を README に書く:
  1. WSL のタスクを止める: `schtasks /Change /TN "RO market tracker" /DISABLE`（動いている取得があれば終わるのを待つ）。
  2. WSL の `serve` を止める。アプリを一度開いていたら、トレイの「終了」で終える（`tray` では窓を閉じても終わらない）。
  3. WSL でコピー先のフォルダを作り（`mkdir -p /mnt/c/Users/<名前>/AppData/Local/ROMarketTracker`）、`python3 -c "import sqlite3; s=sqlite3.connect('data/market.db'); d=sqlite3.connect('<コピー先>/market.db'); s.backup(d); d.close(); s.close()"` でコピーする（WAL の中身ごと一つのファイルになる。`sqlite3` コマンドは要らない。コピー先に DB が既にあっても `backup` が正しく上書きするので、手で消さない。消すと残った `-wal` が新しいファイルに当たって壊れることがある）。
  4. アプリを開く。
- 前の版の DB を開いたときに列を足す今の仕組みがそのまま効く。
- 今の WSL のタスク（`RO market tracker`）は、アプリの初回の起動で、モードが `scheduler` なら .exe を呼ぶものに置き換わり、ほかのモードなら消える（下の 5）。

### 5. 常駐の仕方（取得のモード）

設定は `settings.json` の `mode`: `tray` / `scheduler` / `manual`。初回の既定は **`tray`**（PC の起動時に自動で始めるのは **オフ**）。※ Claude の判断: 友人がまず何もせずに定期取得されるようにしつつ、勝手にスタートアップへ入れない。

| モード | 窓を閉じたとき | 定期取得 | 登録するもの |
|---|---|---|---|
| `tray` | トレイに残る（トレイの「終了」で終わる） | アプリの中で 1 時間ごとに `run_job` | 「PC の起動時に開く」がオンなら、スタートアップ（`HKCU\...\Run` に `"<exe>" --minimized`） |
| `scheduler` | アプリが終わる | タスクスケジューラが 1 時間ごとに `<exe> fetch` | タスク `RO market tracker`（今の `register-task.ps1` と同じ設定: 起動後に取り逃した回を実行、多重起動しない、30 分で打ち切り） |
| `manual` | アプリが終わる | **窓を開いている間だけ**、`tray` と同じくアプリの中で 1 時間ごとに `run_job`。閉じている間は取得しない | なし |

- **モードを切り替えたとき**、アプリは選んだモードに要る登録をし、要らない登録（タスク、スタートアップ）を消す。`manual` にすれば全部消える。これが今回の「外す手段」になる（インストーラが無いため）。`はじめに.txt` に「使うのをやめるときは、手動だけにしてからフォルダを消す」と書く。
- **起動のたびに**（アプリとしての起動＝引数なし・`--minimized` のときだけ。名前付き mutex を取った後。`fetch` は登録に触れない）、登録を今のモードに合わせ直す（両方向）:
  - 今のモードに要る登録が無い、または今の .exe の場所を指していなければ、登録し直す（フォルダを移した、新しい版に入れ替えた、に備える）。
  - 今のモードに要らない登録（タスク `RO market tracker`、スタートアップの値 `ROMarketTracker`）があれば消す。**中身が何を指していても**（WSL を呼ぶ前のタスクでも）消す。理由: DB が 2 つあると順番札（DB の中の行）も 2 つになり、互いを止めないので、同じアイテムを公式に二重に問い合わせてしまう。同じ名前のタスクはこのツールのものだけ、という前提で決めた。開発用の PC で試しに .exe を開いただけでも WSL のタスクは消える。ユーザーはこれでよいと決めた（試した時点で .exe に移ったとみなす）。
- タスクの登録・削除は `schtasks.exe` を呼ぶ（PowerShell を経由しない。実行ポリシーの影響を受けないため）。※ Claude の判断。登録は `schtasks /Create /TN "RO market tracker" /XML <file> /F`。コマンドの引数では「取り逃した回を後で実行」「多重起動しない」「30 分で打ち切り」を指定できず、`/TR` は 261 文字の制限と、空白や日本語を含むパスの引用が危ういため。XML はコードで作り、UTF-16 LE（BOM 付き）で一時ファイルに書く: 1 時間ごとの繰り返しのトリガー、`StartWhenAvailable=true`、`MultipleInstancesPolicy=IgnoreNew`、`ExecutionTimeLimit=PT30M`、`LogonType=InteractiveToken`、`RunLevel=LeastPrivilege`、実行するのは `<exe>` と引数 `fetch`。登録先の確認は `schtasks /Query /TN ... /XML` の `<Command>` を見る。`schtasks` は `creationflags=subprocess.CREATE_NO_WINDOW` で呼び（起動のたびにコンソールの窓が一瞬出ないように）、終了コードと stderr を確かめる。スタートアップは `winreg`。
- `manual` も、窓を開いている間は `run_job` を回す。理由: カード除外価格（`price_pending_cards`）と 60 日の自動停止（`pause_stale`）は `run_job` の中でしか行われず、開く・追加（`attempt_item`）では行われない。回さないと、手動の人のカード付きの取引がずっと `pending` のままになり、「計算を変えない」に反する。最初の会話で「手動だけ: アプリを開いている間だけ取得する」と説明した意味とも合う。※ Claude の判断（builder check の問い 1）。
- アプリの中の定期取得（`tray`、`manual` の窓が開いている間）: 起動して 1 分後に 1 回、その後は前の回の開始から 1 時間ごと。前の回が終わっていなければ次は見送る。`run_job` の記録（`job_runs`）は `fetch` と同じに残すので、画面の「取得の状態」はそのまま意味を持つ。
- 1 台で二つのモードが同時に動かないように、モードの切り替えで前のモードの登録を消す。それでも重なったとき（たとえば切り替え直後）は、今の順番札と 2 時間 45 分の決まりで、問い合わせは増えない。

### 6. 画面の変更

- ヘッダーに **設定（⚙）** を足す。開くと小さなパネル:
  - 定期取得: トレイ常駐／タスクスケジューラ／手動だけ（ラジオ）。それぞれ一行の説明（手動だけ:「アプリを開いている間だけ、1 時間ごとに取得します」）。
  - PC の起動時に開く（`tray` のときだけ選べる）。
  - データの場所（`%LOCALAPPDATA%\ROMarketTracker`）を開くボタン（エクスプローラーで開く）。
  - 版（例 `v0.1.0`）。
- 設定は API で読み書きする: `GET /api/settings`、`POST /api/settings`（今の操作系 API と同じく、専用ヘッダー必須）。
- **切り替えの手順**: (1) 新しいモードに要る登録をする → (2) `settings.json` を書く → (3) 古いモードの要らない登録を消す → (4) 動いているアプリに反映する（アプリの中の定期取得を始める／止める、窓を閉じたときの動きを変える、トレイのアイコン: `tray` に入るときは新しい `Icon` を作って `run_detached()`、出るときは `icon.stop()`。止めた `Icon` は使い回さない）。(1)・(2) で失敗したら、その回に足した登録を取り消し、パネルに赤でエラーを出す（`settings.json` は前のまま）。(3) で失敗したら、設定は新しいモードのまま、消せなかった登録をパネルに黄で出す（次の起動の合わせ直しで消す）。取り消しにも失敗したら、その旨も出す（次の起動の合わせ直しで揃う）。
- `settings.json` は、設定の保存と窓の大きさの保存が別のスレッドから書くので、ロックをかけ、一時ファイルに書いて `os.replace` で置き換える。壊れていれば既定の値で始め、壊れたファイルは `settings.json.bad` に退避する。
- WSL の開発サーバー（`python -m rotracker serve`）ではモードの切り替えは出さない（`GET /api/settings` が `available: false` を返し、⚙ には版だけ出す）。
- **取得の状態の表示**:
  - `manual` のとき、`fetch` が 2 時間を超えて動いていないことを赤（`job_stale`）にしない。代わりにヘッダーに灰色で「定期取得: アプリを開いている間だけ」と出す。アイテムごとの遅れ（`item_overdue`）による警告も `manual` では出さない（取得の失敗と取りこぼしの判定は今のまま出す）。閉じていた間の分は、開いて 1 分後の回で取り戻す。
  - 「3 時間ごとのままかもしれません」のヒントは、`scheduler` のときだけ出し、文言を「設定で、タスクスケジューラを選び直してください」に変える。
- ここに書いたもののほかは、画面の文言・計算・グラフを変えない。Chart.js は `/assets/chart.umd.min.js` から読む（WSL の開発でも同梱のものを使う。`index.html` の CDN の `<script>` と SRI はやめる）。
- `/api/dashboard` の応答と、`item_payload` を返す応答（開く・追加の POST も）に `fetch_mode`（`tray` / `scheduler` / `manual`、WSL の開発では `null` ＝今のまま）を足す。`job_stale` と `item_overdue`（とそれを使う `item_alert`）の抑止は、サーバー側でこの値を見て行う。
- データの場所を開くボタンは `POST /api/app/open-data-dir`（専用ヘッダー必須、`os.startfile` で開く）。WSL の開発では `available: false`。

### 7. アプリの起動の流れ

- サーバーは今の `make_server` を、`127.0.0.1` の **空いているポート**（ポート 0）で立てる。※ Claude の判断: 友人の PC で 8765 がふさがっていても動くように。
- **1 台で 1 つ**: Windows の名前付き mutex（`Local\ROMarketTracker`）を取れたものだけが起動する。取れなかったら、 `%LOCALAPPDATA%\ROMarketTracker\app.json`（ポートと PID）の相手に `POST /api/app/show`（専用ヘッダー必須）を送って既存の窓を前に出させ、自分は終わる。mutex を取れたものは、サーバーを立てた後に `app.json` を書く。
- pywebview と pystray のスレッド:
  - `webview.start()` はメインスレッドで呼ぶ。エンジンは `gui='edgechromium'` に固定する（WebView2 が無いときに別のエンジンへ落ちず、上の 1 のエラーになるように）。
  - サーバーとアプリの中の定期取得は別のスレッド。pystray は `run_detached()` で動かす。
  - `tray` で窓を閉じたときは、`events.closing` で閉じるのを取り消して `window.hide()` する（窓を壊すと `start()` が戻り、開き直せなくなる）。トレイの「開く」と `/api/app/show` は `window.show()` と前面化。
  - トレイの「終了」は、終了中の印を立ててから `window.destroy()` → `start()` が戻ったら、トレイ・サーバーを止めて終わる。`closing` の処理が閉じるのを取り消すのは、モードが `tray` で、かつ終了中の印が無いときだけ（WinForms では `destroy()` も同じ閉じる処理を通るため）。
  - `--minimized`（スタートアップから）のときは窓を `hidden=True` で作る（`start()` には窓が 1 つ要る）。トレイだけが見える。ただし今のモードが `tray` でなければ `--minimized` を無視し、登録を合わせ直してから窓を普通に出す（見えず閉じられないプロセスを残さないため）。
- 窓の題名は「RO 相場トラッカー」、大きさは前回のものを `settings.json` に覚える。※ Claude の判断。
- ログ: アプリは何日も動くので、日付が変わったら `logs\YYYY-MM-DD.log` を切り替える。windowed の .exe では `sys.stderr` が `None` なので、画面への出力の handler は付けない。
- 終了時は取得中なら終わるのを待たずに止める（順番札はリース切れで外れる。今の仕組み）。

### 8. コードの分け方

- 取得・DB・計算の中身（`acquire` `api` `cards` `db` `fetch` `items` `normalize` `schedule` `search` `slot` `aggregate.js`）は変えない。変えるもの:
  - `cli.py`: 引数なし（.exe のアプリ）と `--minimized` を受ける（サブコマンドの `required=True` をやめる）。DB・ログの既定を `paths.py` から取る。.exe では `_import_config` を呼ばない。
  - `config.py`: `import yaml` を関数の中へ。
  - `server.py`: `chart.umd.min.js` の配信、`/api/settings`、`/api/app/show`、`/api/app/open-data-dir`。アプリの層からの呼び出し先（窓を出す、データの場所を開く、モードの変更）は `make_server` に関数として渡す（無ければ `available: false`）。
  - `dashboard.py`: `fetch_mode` を受け取り、応答に入れ、`manual` では `job_stale`・`item_overdue` を立てない。`schedule_hint` は `scheduler` か開発（`null`）のときだけ。
  - `index.html`・`report.js`・`report.css`: Chart.js の読み先、⚙ と設定パネル、「定期取得: アプリを開いている間だけ」の表示、ヒントの文言（開発では今の文言のまま）。
  - README。
- 足すもの:
  - `rotracker/paths.py`: .exe か開発かで、DB・ログ・設定の場所を決める。
  - `rotracker/settings.py`: `settings.json` の読み書き。
  - `rotracker/winreg_tasks.py`（名前は builder に任せる）: タスクとスタートアップの登録・削除・確認。Windows 以外では何もしないか、テスト用の偽物を差す。
  - `rotracker/app.py`: 窓（pywebview）・トレイ（pystray）・定期取得のスレッド・1 台で 1 つ。**この層だけが pywebview と pystray を import する**（Electron / Tauri に移るときはここを捨てる）。
- 窓・トレイ以外（設定、登録、モードの切り替え、表示の判定）は、Windows でなくてもテストできるように、OS への呼び出しを差し替えられる形にする。

### 9. テスト

- 今のテスト（WSL）はそのまま通す。
- 足すテスト（WSL で動く）: 置き場所の決定、設定の読み書きと壊れた `settings.json` の扱い、モード切り替えでの登録・削除の呼び出し（偽物で確かめる）、起動時の登録の直し、`manual` での表示の判定、`/api/settings` の API。
- Windows でしか確かめられないもの（実際の schtasks・レジストリ・WebView2・トレイ・ビルドした .exe）は、計画に**手で確かめる手順**として書く。

## builder に任せること

- pywebview・pystray・PyInstaller の具体的な版と設定（版は固定する）。
- アイコンの絵（仮のもので可）。
- 設定パネルの細かい見た目（今の画面の作法に合わせる）。
- `app.json` の書き方の細部、トレイのメニューの並び（少なくとも「開く」「今すぐ取得」「終了」）。

## レビューの記録

このプロジェクトでは、spec のレビューを Codex ではなく、新しく起動した別の Claude のエージェントで行う（ユーザーの指示、2026-12-13）。分類は D（欠陥）・S（範囲外の提案）・H（ユーザーの判断が要る）。

- 作り手の目での確認（builder check）: 問い 2 件（`manual` でのカード除外価格と自動停止、起動時に要らない登録と WSL のタスクを消すか）。どちらも Claude の判断で決めて反映した（5 の該当箇所）。
- 1 回目（HEAD 642aedb）: CHANGES_REQUESTED。D 7 件（schtasks の XML 登録、変える既存ファイルの一覧と `fetch_mode`、yaml の import と config の読み込み、pywebview・pystray のスレッドと閉じ方、切り替えの手順と失敗時の取り消し・`settings.json` の同時書き込み、データの場所を開く API、引き継ぎの手順）を直した。
- 1 回目の H 2 件はユーザーが決めた: zip はリンクで配る（Google Drive など）／起動時に WSL のタスクも消す（試しに開いただけでも）。S 4 件（名前付き mutex、日ごとのログと stderr、zip の中からの起動の検出、.exe の版情報）は Claude の案として入れた。
- 2 回目（HEAD f52d666）: CHANGES_REQUESTED。D 6 件（切り替え時のトレイのアイコン、`tray` 以外での `--minimized`、schtasks のコンソールの窓、zip の中からの起動の守りの限界と案内、引き継ぎのコピー先のフォルダと `sqlite3` コマンド、終了がアプリ自身の閉じる処理で取り消されること）を直した。S 1 件（切り替えで設定を先に書く順）は Claude の案として入れた。
- 3 回目（HEAD 97a3608）: CHANGES_REQUESTED。D 2 件（引き継ぎで DB を手で消すと残った WAL で壊れうる、合わせ直しを `fetch` で行わないこと）を直した。レビュー役が「どちらも一文の直しで、全体の再レビューは要らない」としたので、ここで打ち切った。
- 残る限界: レビューしたエージェントは会話そのものを見ておらず、Claude が並べたユーザーの決定だけを見た。pywebview・pystray・schtasks の実際の動きは Windows で確かめていない（計画の手での確認に回す）。zip の大きさは見積もり。
- ユーザーの承認: 2026-12-13、「承認」（HEAD 8d952ac の版に対して）。
