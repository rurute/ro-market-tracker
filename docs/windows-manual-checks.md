# Windows での手の確認（v0.1.0 を配る前）

計画 `docs/superpowers/plans/2026-12-13-windows-app.md` の Task 9 Step 7 と、最後のレビューで足した項目。結果は PR の説明に書く。

## 準備

1. GitHub Actions の `build-windows` を動かす（`docs/development.md` の「ビルド」。`main` に入る前はテスト用のタグで）。Windows でのテストとビルドが通ったことを確かめ、Artifacts の `ROMarketTracker-zip`（#5 からは `ROMarketTracker-build`）をダウンロードする。中の `ROMarketTracker-0.1.0.zip` の大きさを書き留める。
2. 確かめるのは、その zip を展開したもの。

## 確認する項目

1. zip を展開せずに中の exe を開く → ダイアログが出るか、「Failed to load Python DLL」で止まる（どちらが出たか書き留める）。
2. 「すべて展開」 → `はじめに.txt` の名前が化けていない。`LICENSES\` がある。7-Zip などの別の展開ツールでも同じか。
3. 開く → 窓が出る、グラフが出る、⚙ に `v0.1.0`。exe のプロパティの「詳細」に版が出る。開くときにコンソールの窓が一瞬も出ない。
4. 検索して 1 つ追加する → 取得されてグラフが出る。
5. 窓を閉じる → 固まらずにトレイに残る。「開く」で戻る。exe をもう一度開くと、既存の窓が前に出る（2 つ目は起動しない）。
6. 最大化 → 閉じてトレイへ → 「開く」で最大化のまま戻る。最大化 → 最小化 → 「開く」でも同じ。
7. トレイに 2 時間以上置く → 「開く」で最終確認が新しい。アイテムの詳細の下に次の取得の予定が出ている。赤が出ていない。
8. 「PC の起動時に開く」をオン → `reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v ROMarketTracker` に `"<exe>" --minimized`。サインインし直すとトレイだけが出る。トレイの「開く」ですぐに窓が出る。
9. **トレイ常駐のままサインアウトとシャットダウン**（窓を出したままと隠したままの両方）→ 「このアプリがサインアウトを妨げています」が出ない。再びサインインした後に問題なく起動する。`%TEMP%` に WebView2 の `tmp*` フォルダが残っていない。
10. タスクスケジューラに切り替える → `schtasks /Query /TN "RO market tracker" /XML` の `Command` が exe を指す。プロパティの「条件」でバッテリーの 2 つのチェックが外れている。Run の値が消えている。トレイが消える。窓を閉じるとアプリが終わる。`schtasks /Run /TN "RO market tracker"` → コンソールの窓が出ず、パスワードも聞かれず、`%LOCALAPPDATA%\ROMarketTracker\logs` に `fetch done`。
11. 「開いている間だけ」に切り替える → タスクも Run の値も無い。ヘッダーが灰色の「定期取得: アプリを開いている間だけ」。窓を閉じるとプロセスが終わる。
12. トレイ → 開いている間だけ → トレイ を素早く切り替える → トレイのアイコンが 1 つだけ。「終了」の後、タスクマネージャーにプロセスが残らない。
13. 起動して数秒のうちにトレイの「終了」、取得の途中に「終了」 → どちらもプロセスが残らない。
14. フォルダを別の場所に移して開く（タスクスケジューラのとき）→ タスクの登録先が新しい場所に直る。
15. 2〜3 時間トレイ常駐で置く → ログに毎時の `fetch done`。
16. （できれば）WebView2 の無い PC → 案内のダイアログが出て、プロセスが残らない。
17. 友人がやめるときの手順: 「開いている間だけ」にする → 窓を閉じる → フォルダを消す → `reg query` と `schtasks /Query` で何も出ない。
18. タスクスケジューラのモードで、起動してから窓が出るまでの時間を書き留める。

## インストーラと更新（#5）

spec `docs/superpowers/specs/2026-12-14-installer-update-design.md` の 8 で Windows に回したもの。結果は PR の説明に書く。

### 準備

1. 版の違う 2 つの setup を用意する。
   - 古い版 A: このブランチで `build-windows` を「Run workflow」（または手元で `scripts/build-windows.ps1`）。Artifacts の `ROMarketTracker-build` に `ROMarketTracker-setup-0.1.0.exe` と zip がある。
   - 新しい版 B: 捨てるブランチ（または手元の作業コピー）で `rotracker/__init__.py` の `__version__` を `0.1.1` にしてもう一度作る → `ROMarketTracker-setup-0.1.1.exe`。リポジトリには入れない。
2. 偽の Release を置くフォルダ（例 `C:\fake-release\`）に B の setup を置き、ハッシュを取る: `certutil -hashfile C:\fake-release\ROMarketTracker-setup-0.1.1.exe SHA256`（出た 16 進を小文字・空白なしで使う）。
3. 同じフォルダに `latest.json` を作る:

   ```json
   {
     "tag_name": "v0.1.1",
     "html_url": "http://127.0.0.1:8000/",
     "assets": [
       {
         "name": "ROMarketTracker-setup-0.1.1.exe",
         "browser_download_url": "http://127.0.0.1:8000/ROMarketTracker-setup-0.1.1.exe",
         "digest": "sha256:<certutil の 16 進>"
       }
     ]
   }
   ```

4. そのフォルダで `python -m http.server 8000 --bind 127.0.0.1` を動かしておく。
5. アプリは、偽の Release を見るように起動する: PowerShell で `$env:ROTRACKER_UPDATE_URL = 'http://127.0.0.1:8000/latest.json'` の後に `& "$env:LOCALAPPDATA\Programs\ROMarketTracker\ROMarketTracker.exe"`（スタートメニューやトレイからの起動では効かない。自動の確認は起動の 60 秒後。待てなければ ⚙ の「更新を確認」）。開き直したアプリは setup から起動されるので、環境変数は引き継がれる。
6. setup のログは `%LOCALAPPDATA%\ROMarketTracker\logs\setup-<版>.log`、ダウンロードは `%LOCALAPPDATA%\ROMarketTracker\updates\`。

### 確認する項目

1. **新しく入れる**: A の setup を開く → 管理者の許可を聞かれない。ようこそ・入れ先・確認のページが出ず、進み具合と最後の「RO Market Tracker を開く」（オン）だけ。入れ先が `%LOCALAPPDATA%\Programs\ROMarketTracker`、そこに `unins000.exe` がある。スタートメニューとデスクトップに「RO Market Tracker」の 2 つ。終えるとアプリが開く。
2. **上書きで入れる**: 何かアイテムを追加し、モードを変えておく → A の setup をもう一度（画面ありで）入れる → データとモードがそのまま。`{app}\_internal` の日時が新しい。「設定」→「アプリ」の登録が 1 つだけ。
3. **画面ありで、アプリを開いたまま setup**: → 「RO Market Trackerが動いているか、取得の途中です。アプリを終了するか、少し待ってから OK を押してください」が出る。アプリを終了して OK → 入れ終わる。
4. **再起動して更新**: 準備の 5 で起動 → ヘッダーが「ダウンロードしています… N%」→「更新の準備ができました v0.1.1」と「再起動して更新」→ 押す → アプリが閉じ、進み具合の窓が出て、新しい版で開き直す。⚙ の版が `v0.1.1`。setup のログ（%LOCALAPPDATA%\ROMarketTracker\logs\setup-<版>.log）に、ファイルが使用中で再試行した記録が無いこと。（試し終えたら、A を入れ直して次の項目へ）
5. **ready のまま閉じる**: ready になったら、トレイの「終了」（「開いている間だけ」・タスクスケジューラなら窓を閉じる）→ 何も出ずに入れ替わり、次の起動の ⚙ が `v0.1.1`。setup のログ（%LOCALAPPDATA%\ROMarketTracker\logs\setup-<版>.log）があり、ファイルが使用中で再試行した記録が無いこと。
6. **ready のままサインアウト**: → 入れ替わらない（次のサインインの後も `v0.1.0`）。「このアプリがサインアウトを妨げています」が出ない。
7. **取得の途中に「再起動して更新」**: タスクスケジューラのモードで `schtasks /Run /TN "RO market tracker"` の直後に押す → 「取得の途中です。終わってから押してください」。
8. **setup の最中にアプリを手で開く**: 4 の進み具合の窓が出ている間に、スタートメニューから開く → 「更新しています。少し待ってから開いてください」。
9. **setup を 2 つ開く**: A の setup を画面ありで開き、最初の画面のうちにもう 1 つ開く → 2 つ目が「更新の途中です。少し待ってからもう一度開いてください」を出して終わる。
10. **digest 違い**: `latest.json` の `digest` の 1 文字を変えて起動 → ready にならず、「ダウンロードできませんでした: SHA-256 が合いません」。`updates\` に setup も `.part` も残らない。
11. **入れ替えの失敗（待ちの時間切れ）**: 取得の mutex を握り続ける PowerShell を用意する。setup の mutex ができたら取得の mutex を作って握る（アプリは取得の途中だと「再起動して更新」を断るので、押した後に握る）:

    ```powershell
    $m = $null
    while (-not $m) {
      try { [System.Threading.Mutex]::OpenExisting('Local\ROMarketTrackerSetup').Dispose(); $m = New-Object System.Threading.Mutex($false, 'Local\ROMarketTrackerFetch') }
      catch { Start-Sleep -Milliseconds 100 }
    }
    Read-Host '握っています。Enter で放す'
    ```

    これを動かしたまま、ready のアプリで「再起動して更新」を押す → 約 60 秒後、setup が何もせずに終わり、**古い版（v0.1.0）で開き直す**（`InitializeSetup` が False でも `DeinitializeSetup` が固定の入れ先の .exe を開く）。開き直したアプリに「v0.1.1 に更新できませんでした。ログ: …」。setup のログに「The app or fetch is still running after 60 seconds」。`{app}` のファイルは変わっていない。Enter で放してから次へ。
12. **アンインストール**（タスクスケジューラのモードで）: 「設定」→「アプリ」から → 終わった後、`schtasks /Query /TN "RO market tracker"` と `reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v ROMarketTracker` に何も無い。「データ（%LOCALAPPDATA%\ROMarketTracker）も消しますか？」が出て、既定は「いいえ」。「いいえ」→ データは残り、`updates\` は消えている。もう一度入れて「はい」→ フォルダごと消える。ショートカットも消える。
13. **zip のアプリ**: zip を展開したものを、準備の 5 と同じく環境変数つきで開く → 「新しい版 v0.1.1 があります」と「ダウンロードのページを開く」→ 押すとブラウザが `html_url` を開く。自動では入れ替わらない（終了しても setup が動かない）。
14. **zip から移る**: zip のアプリをタスクスケジューラのモードで使っておく → 終了 → setup で入れる → 開いたアプリでタスクの `Command` が `%LOCALAPPDATA%\Programs\ROMarketTracker\ROMarketTracker.exe` を指す。データがそのまま。
15. **SmartScreen の出方を書き留める**: ダウンロードした setup を初めて開くとき、自動の更新（4・5）のとき、それぞれ何が出たか。

## 設定パネルのリンク

spec `docs/superpowers/specs/2026-12-19-about-links-design.md`。インストーラ版と zip 版の両方で確かめる。

1. 歯車のボタン → パネルの一番下に「© 2026 rurute · MIT License」と非公式の注意、データの出どころが出ている。
2. 「GitHub のページを開く」→ 普段のブラウザで `https://github.com/rurute/ro-market-tracker` が開く。アプリの窓の中のページは変わらない。
3. 「RO 公式ツールを開く」→ 同じく `https://rotool.gungho.jp/item/` が開く。
