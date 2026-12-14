# RO 相場トラッカー 拡張: インストーラと自動更新 設計

日付: 2026-12-14（Issue #5）

前提の設計: `2026-12-13-windows-app-design.md`（とそれが前提にするもの）。この文書に書いていないことは、それらの決まりをそのまま引き継ぐ。取得・計算・画面の中身は変えない。

## 目的と理由

Windows アプリを友人数人に配っている（配っていく）。**一番困るのは、友人が新しい版が出たことに気づかないこと**（ユーザー談）。そこで:

- アプリが自分で新しい版を見つけ、裏で取ってきて、「再起動して更新」で入れ替えられるようにする。
- そのために、入れ替えの受け皿になるインストーラ（とアンインストーラ）を作る。アンインストールでは、アプリが作った登録（タスクスケジューラのタスク、スタートアップ）も消す。

更新の動きは、ユーザーの別のアプリ **battery-hub**（electron-updater ＋ NSIS のワンクリックのインストーラ）に倣う（ユーザーの指定）。

## ゴール／非ゴール／アンチゴール

- ゴール
  - `ROMarketTracker-setup-<版>.exe` を実行すると、画面の操作なしにユーザーごとに入り、スタートメニューとデスクトップにショートカットができ、アプリが開く。管理者権限は要らない。
  - Windows の「アプリ」から外せる。外すと、タスク `RO market tracker` とスタートアップの値 `ROMarketTracker` も消える。データ（`%LOCALAPPDATA%\ROMarketTracker`）を消すかは聞く（既定は残す）。
  - 入れたアプリは、起動の 1 分後と、その後 6 時間ごとに新しい版を確かめ、見つけたら裏でダウンロードし、終わったら「再起動して更新」を出す。押せば入れ替わって開き直す。押さずに終了しても、そのときに黙って入れ替わる。
  - ⚙ の版の横に「更新を確認」のボタン。
  - データと取得のモード、登録は、更新の前後でそのまま。
- 非ゴール
  - コード署名（やらない。決定済み）。
  - 差分更新、ロールバック、更新のチャンネル（ベータなど）。
  - 更新を止める設定。※ Claude の判断（battery-hub にも無い。友人が気づかないことを防ぐのが目的なので）。
- アンチゴール
  - 改ざんされた、または壊れたファイルを入れてしまうこと（ダウンロードは必ず SHA-256 で確かめる）。
  - 更新やアンインストールで、データ（DB）が消える・壊れること。
  - アンインストールの後に、外す手段の無い登録が残ること（引き継ぎ）。
  - 取得の途中で .exe が入れ替わって失敗し続けること、更新が失敗し続けているのに気づけないこと。

## 方式（Approaches）

| 案 | 内容 | トレードオフ |
|---|---|---|
| 1. Inno Setup ＋ 知らせるだけ | 新しい版を見つけたらヘッダーに出し、押すとブラウザで Release のページを開く | 作る量が最小。友人はダウンロードして setup を実行する手間が残る |
| **2. Inno Setup ＋ アプリが取ってきて入れ替える（採用）** | battery-hub と同じ: 裏でダウンロード →「再起動して更新」／終了時に入れ替え | 友人の手間が最小。ダウンロード・照合・自分の入れ替えの扱いが増える |
| 3. インストーラを自作（Python） | 道具が増えない | 「アプリ」一覧への登録、アンインストール、動いているアプリの扱いを全部自分で書く |

ユーザーは 2 を選んだ。

版の情報の置き場所:

| 案 | トレードオフ |
|---|---|
| **A. このリポジトリを public にし、GitHub Releases を見る（採用）** | タグを打つだけで済む。ソースが見える |
| B. 配布専用の public リポジトリ | ソースは private のまま。別リポジトリへ書くトークンの管理が要る |
| C. Google Drive に版の情報を置く | リリースのたびに手作業。Drive のリンクはプログラムから読むのに不安定 |

ユーザーは A を選んだ（公開に支障がないかは確認済み: 秘密の値は履歴に無い）。public にする前にドキュメントを整理する（Issue #7）。順番: この作業の merge → #7 → public にする → 最初の `v*` タグ。

## 決まっていること

### 1. インストーラ（Inno Setup 6）

- スクリプトは `packaging/installer.iss`。版は `rotracker.__version__` をビルドのときに渡す（`iscc /DAppVersion=<版>`）。
- **ユーザーごとに入れる**: `PrivilegesRequired=lowest`、入れ先は `{localappdata}\Programs\ROMarketTracker`（固定。選ばせない）。`AppId` は固定の GUID（版をまたいで同じ。上書きの更新とアンインストールの登録がこれで一つになる）。
- **画面はほぼ出さない**（battery-hub のワンクリックに倣う）: ようこそ・入れ先・スタートメニューのフォルダ・確認のページを出さない。進み具合と、最後の「ROMarketTracker を開く」（既定でオン）だけ。言語は日本語（Inno Setup 同梱の `Japanese.isl`）。
- ショートカット: スタートメニューとデスクトップ（「RO 相場トラッカー」）。
- 中身は PyInstaller の出力フォルダ（`dist\ROMarketTracker\`）全部と `はじめに.txt`・`LICENSES\`。上書きのときは、前の版のファイルで新しい版に無いものも消す（`[InstallDelete]` で `{app}\_internal` を消してから入れる。PyInstaller の依存の入れ替えで古い DLL が残らないように）。※ Claude の判断。
- **動いているアプリ・取得を待つ**: アプリ（mutex `Local\ROMarketTracker`）と、`fetch`（新しく足す mutex `Local\ROMarketTrackerFetch`、下の 4）が動いている間は入れ替えない。
  - 画面ありで実行したとき: `AppMutex` に両方の名前を渡し、「閉じてください」を出す（Inno Setup の標準）。
  - 自動更新で黙って実行したとき（`/SILENT`・`/VERYSILENT`）: `[Code]` の `InitializeSetup` で、両方の mutex が無くなるまで最大 60 秒待つ（アプリは setup を起動した直後に終わるので、その終わりを待つ。`fetch` は最長 30 分だが、たいてい数十秒）。60 秒で無くならなければ、何もせずに終わる（終了コードは 0 以外）。次のアプリの起動で、まだ新しい版があれば同じ流れをもう一度通る。※ Claude の判断。
- setup のログ: 自動更新ではアプリが `/LOG="<データの場所>\logs\setup-<版>.log"` を渡す（失敗の調べ用）。
- **アンインストール**:
  - アプリか `fetch` が動いていれば、閉じるよう求める（`AppMutex`）。
  - ファイルを消す前に `{app}\ROMarketTracker.exe unregister` を実行し（`[UninstallRun]`、窓を出さず、終わるのを待つ）、タスクとスタートアップの値を消す。失敗してもアンインストールは続ける。
  - 消した後、「データ（%LOCALAPPDATA%\ROMarketTracker）も消しますか？」と聞く（既定は「いいえ」）。「はい」ならフォルダごと消す。黙ってのアンインストール（`/SILENT`）では聞かずに残す。
  - 更新のダウンロードの置き場所（`%LOCALAPPDATA%\ROMarketTracker\updates\`）は、データを残すときも消す。

### 2. `unregister`（.exe の新しいサブコマンド）

- タスク `RO market tracker` とスタートアップの値 `ROMarketTracker` を、**指す先が何であっても**消す（`registrations.py` の backend の `delete_task` / `delete_run`）。無ければ何もしない。`settings.json` は変えない（データを残して入れ直したら、起動時の合わせ直しで今のモードの登録が戻る）。
- どれかの削除に失敗したら、ログに書き、終了コード 1。窓もダイアログも出さない。
- mutex は取らない。アプリが動いていても動く（ただし Inno Setup がアプリを先に閉じさせている）。
- .exe でだけ動く。開発（`python -m rotracker unregister`）では、今の「アプリはビルドした .exe でだけ動きます」と同じく何もせず終了コード 2。※ Claude の判断（開発の PC の WSL のタスクを消さないため）。

### 3. 更新の確認と取得

#### 動かす条件

- **入れたアプリ**（setup で入れたもの）でだけ、自動の確認・ダウンロード・入れ替えをする。見分け方は builder に任せる（例: .exe と同じフォルダに Inno Setup のアンインストーラ `unins000.exe` があるか）。
- **zip から展開したアプリ**: 確認はするが、ダウンロードはしない。新しい版があれば、ヘッダーに「新しい版 v0.2.0 があります［ダウンロードのページを開く］」と出し、押すとブラウザで Release のページを開く。※ Claude の判断（zip を使う人も気づけるように。入れ替えの受け皿が無いので取ってはこない）。
- **開発**（`python -m rotracker serve`）: 確認しない。⚙ には今のとおり版だけ。
- `fetch`（タスクスケジューラから）・`unregister` は確認しない。

#### いつ確かめるか

- アプリの起動の 1 分後に 1 回、その後は 6 時間ごと（battery-hub と同じ）。トレイに隠れていても確かめる。
- ⚙ の「更新を確認」で、すぐに 1 回。
- ダウンロードが済んで「再起動して更新」を待っている間は、もう確かめない（battery-hub と同じ。確認の失敗で「再起動して更新」が消えないように）。
- 自動の確認の失敗（ネットが無い、GitHub が答えない）は何も出さない（ログにだけ書く）。手で押したときは、理由を ⚙ に出す。

#### 何を見るか

- `GET https://api.github.com/repos/rurute/ro-market-tracker/releases/latest`（下書きと pre-release は含まれない）。`User-Agent: ROMarketTracker/<版>`、`Accept: application/vnd.github+json`。システムのプロキシの設定に従う（`127.0.0.1` への呼び出しとは違い、プロキシを外さない）。タイムアウトは 30 秒。※ Claude の判断。
- 確認の先は、環境変数 `ROTRACKER_UPDATE_URL` があればそちらにする（手での確かめ用。public にする前や、ローカルの偽の Release で試すため）。※ Claude の判断。
- 新しいかどうか: `tag_name` から先頭の `v` を除き、`X.Y.Z` の数の並びとして `__version__` より**大きい**ときだけ新しいとする。形が違う（数でない、`-` 付きなど）ものは無視する。
- 使う添付ファイル: 名前が `ROMarketTracker-setup-<版>.exe` のもの。その `digest`（`sha256:<16進>`）を照合に使う。添付が無い、`digest` が無いときは、入れたアプリでも zip のときと同じ「ダウンロードのページを開く」の表示に落とす（確かめられないものは入れない）。

#### ダウンロード

- 置き場所は `%LOCALAPPDATA%\ROMarketTracker\updates\`。`<名前>.part` に書き、終わったら SHA-256 を確かめ、合えば `<名前>` に名前を変える。合わなければ消し、失敗として扱う。
- 前に取ったもの（今の版と同じか古い setup、途中の `.part`）は、アプリの起動のときに消す。
- 失敗したら、次の確認（6 時間後、または手で押したとき）でやり直す。手で押したときの失敗だけ、理由を ⚙ に出す。
- ダウンロード中は ⚙ に「ダウンロードしています… 42%」と出す。

#### 入れ替え

- **「再起動して更新」を押したとき**: setup を `/SILENT /SUPPRESSMSGBOXES /NORESTART /LOG=...` と、開き直しの印（下）を付けて、アプリの子でないプロセスとして起動し（アプリが終わっても setup が道連れにならないように）、アプリはトレイの「終了」と同じ流れで終わる。setup は進み具合の小さな窓だけを出し、終わったらアプリを開き直す。
- **準備ができたまま終了したとき**: アプリの終わり（`shutdown` の後）に、setup を `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=...` で、開き直しの印を付けずに起動する。対象はユーザーが終えたとき: トレイの「終了」、`scheduler` と `manual` で窓を閉じたとき。**Windows のサインアウト・シャットダウン・タスクマネージャーで終わるときは起動しない**（次の起動の後、また「再起動して更新」が出る）。
- 開き直しの印の渡し方（setup のコマンドラインの独自の引数など）は builder に任せる。開き直すのは `ROMarketTracker.exe`（引数なし。モードが `tray` でも窓を出す）。
- setup を起動できなかったら、アプリは終わらずに ⚙ とヘッダーにエラーを出す。

#### 画面

- `GET /api/update`: `{available, status, current, latest, percent, release_url, message}`。`available: false` は開発のとき。`status` は `idle` / `checking` / `downloading` / `ready`（入れ替えの準備ができた）/ `notify`（新しい版があるが取ってこない: zip のときと、確かめられないとき）/ `error`（手で押した確認の失敗のときだけ）。
- `POST /api/update/check`（手で確認）、`POST /api/update/install`（再起動して更新）、`POST /api/update/open-page`（Release のページをブラウザで開く。`os.startfile` で `https://` の URL だけ）。どれも今の操作系 API と同じく専用ヘッダー必須。
- ヘッダー: `ready` なら「更新の準備ができました v0.2.0［再起動して更新］」、`notify` なら「新しい版 v0.2.0 があります［ダウンロードのページを開く］」。今の取得の状態の表示の横に、目立ちすぎない色で。
- ⚙: 版の表示の横に「更新を確認」。その下に状態の一行（確認中／最新です／ダウンロード中 42%／準備ができました［再起動して更新］／エラーの理由）。
- 画面は、開いたとき・⚙ を開いたとき・今の定期の読み直し（`RELOAD_EVERY_MS`）のときに `/api/update` を読む。⚙ で確認中かダウンロード中の間は、数秒ごとに読む。※ Claude の判断。

### 4. `fetch` の mutex

- `fetch` は始めに名前付き mutex `Local\ROMarketTrackerFetch` を作り、終わるまで持つ（.exe のときだけ。取れなくても、同時に走るのを止めはしない: 二重の取得は今の順番札が防ぐ）。setup がこれを見て、取得の途中で .exe を入れ替えないようにする。

### 5. コードの分け方

- 足す: `rotracker/updater.py`（OS に依らない更新の流れ: 確認・版の比較・ダウンロード・照合・状態。HTTP、時計、ファイルの場所、setup の起動は差し替えられる形にして、WSL でテストする）。
- 変える: `cli.py`（`unregister`、`fetch` の mutex）、`appcore.py`（更新の流れを持ち、終了時の入れ替えを決める）、`app.py`（setup の起動、終了の理由の区別。サインアウト等は今 `on_form_closing` で見分けている）、`server.py`（`/api/update*`、`AppHooks` に更新の関数）、`index.html`・`report.js`・`report.css`（ヘッダーの表示と ⚙）、`scripts/build-windows.ps1`（setup を作る）、`.github/workflows/build-windows.yml`（setup を成果物と Release に付ける）、`packaging/release-notes.md`、`packaging/はじめに.txt`、README、`docs/windows-manual-checks.md`。
- 取得・DB・計算は変えない。

### 6. ビルドとリリース

- `build-windows.ps1`: 今の zip の後に、Inno Setup の `ISCC.exe` で `dist\ROMarketTracker-setup-<版>.exe` を作り、リポジトリの `dist\` にコピーする。`ISCC.exe` の場所は引数で渡せ、無ければ標準の場所を探す。
- ワークフロー: Inno Setup が runner に無ければ入れる（版を固定）。成果物と Release に、setup と zip の両方を付ける。Release は下書きでも pre-release でもない普通の Release にする（`/releases/latest` に出るように。今のまま）。
- `packaging/release-notes.md`: setup を勧め、zip は「入れずに使いたい人向け（自動更新しない）」と書く。
- 版の決まりは今のまま（`__version__` とタグが同じでなければ止まる）。

### 7. 今使っている人の移り方

- zip のアプリから setup に移る: 古いフォルダの窓を閉じる（トレイ常駐ならトレイの「終了」）→ setup を実行 → 開いたアプリが、起動時の合わせ直しでタスク・スタートアップの登録を新しい場所の .exe に向け直す（今の仕組み）→ 古いフォルダを消す。データはそのまま使う。`はじめに.txt` と README に書く。

### 8. テスト

- WSL で: 版の比較、Release の JSON の読み取り（添付・`digest` が無いとき）、状態の移り変わり（確認 → ダウンロード → 照合 → 準備）、照合の失敗、前のダウンロードの片付け、入れたアプリ／zip／開発の分かれ、終了の理由ごとの入れ替えの有無、`/api/update*`、`unregister`（偽の backend で）、`ROTRACKER_UPDATE_URL`。
- Windows でしか確かめられないもの（Inno Setup の実際の動き、黙っての入れ替えと開き直し、mutex を待つこと、アンインストールでの登録とデータの扱い、SmartScreen の出方）は、`docs/windows-manual-checks.md` に手での確かめとして足す。リポジトリが private の間は、`ROTRACKER_UPDATE_URL` でローカルの偽の Release（`python -m http.server` で JSON と setup を出す）を使って確かめる。

## builder に任せること

- Inno Setup の具体的な版、`AppId` の GUID、`.iss` の細部（`[Code]` の書き方を含む）。
- 「入れたアプリ」の見分け方、開き直しの印の渡し方。
- ヘッダーの表示と ⚙ の細かい見た目（今の画面の作法に合わせる）。
- ダウンロードの進み具合の数え方の細部。
