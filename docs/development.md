# 開発する人へ

RO Market Trackerのビルド、開発、仕組みの説明。使い方は [README](../README.md) を見る。

- 設計: `docs/superpowers/specs/2026-12-13-ro-market-tracker-design.md`
- `docs/superpowers/` は、機能ごとの設計（`specs/`）と実装の計画（`plans/`）の記録。古いものには、今は使っていない WSL 時代の手順も残っている
- Windows での手の確認の手順: [`docs/windows-manual-checks.md`](windows-manual-checks.md)
- ライセンス: MIT（[`LICENSE`](../LICENSE)）

## Windows アプリの細目

README の使い方に書いていない細目。

- 「PC の起動時に開く」は、スタートアップの値 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` の `ROMarketTracker`
- 更新の確認は、起動の 1 分後とその後 6 時間ごと。GitHub の最新の Release（`/releases/latest`）を見て、新しい版の setup を `updates\` にダウンロードし、Release の `digest`（SHA-256）で照合する。サインアウトやシャットダウンのときは入れ替えない。同じ版で 3 回続けて失敗すると、終了時の入れ替えはやめる
- アンインストールは、タスクとスタートアップの値を `ROMarketTracker.exe unregister` で消す。データを消すかは聞き（既定は「いいえ」）、`updates\` はどちらでも消す
- 設計: `docs/superpowers/specs/2026-12-13-windows-app-design.md`、`docs/superpowers/specs/2026-12-14-installer-update-design.md`

## ビルド

`ROMarketTracker-<版>.zip` と `ROMarketTracker-setup-<版>.exe` は GitHub Actions（`.github/workflows/build-windows.yml`）が Windows の上で作る。手元の Windows に Python は要らない。PyInstaller は WSL から Windows 用の .exe を作れないため。

- 「Run workflow」のボタンは、ワークフローのファイルが既定のブランチ（`main`）に入ってから出る。それまではタグを push して動かす。
- **試しに作る**: GitHub の Actions タブ → `build-windows` → 「Run workflow」。終わったら、その実行の「Artifacts」から `ROMarketTracker-build` をダウンロードする（zip と setup が、もう 1 段 zip に包まれている）。
- **リリースする**: `rotracker/__init__.py` の `__version__` を上げて commit し、同じ版のタグを push する（例 `git tag v1.0.2 && git push origin v1.0.2`）。タグと `__version__` が違えば止まる。通れば、そのタグの GitHub Release が**下書き**で作られ、setup と zip が一度に付く。Release のページで下書きを開き、本文の「変更点」に今回の変更を書いてから「Publish release」で公開する（pre-release にはしない）。アプリが見る `/releases/latest` は下書きを含まないので、公開するまで誰にも更新は届かない。

ワークフローの流れ: Windows でテスト（`python -m unittest discover -s tests`）→ `scripts/build-windows.ps1 -PythonExe <Python 3.12>`。スクリプトは、リポジトリを `%TEMP%\rotracker-build` へ `robocopy` でコピー → venv を作って `requirements-windows.txt`（版を固定）を入れる → アイコンと版情報を作る → PyInstaller（onedir）→ `はじめに.txt` とライセンス文（`LICENSES\`）を入れる → zip（`packaging/make_zip.py`。日本語のファイル名を UTF-8 で書く）→ Inno Setup 6 の `ISCC.exe` で setup（`packaging/installer.iss`。`/DAppVersion=<版>`）→ zip と setup をリポジトリの `dist\` にコピー。`ISCC.exe` は `-Iscc <path>` で渡せ、省くと `Program Files (x86)` と `Program Files` の `Inno Setup 6\` を探す。runner に Inno Setup が無ければ、ワークフローが choco で入れる。ライセンス文が見つからない同梱パッケージが 1 つでもあれば失敗する。

Python 3.12 と Inno Setup 6 のある Windows なら、手元でも同じスクリプトで作れる（`-PythonExe` を省くと `py -3.12`）: `powershell.exe -ExecutionPolicy Bypass -File scripts/build-windows.ps1`。その場合、試すのはリポジトリの `dist\` の setup か、zip を「すべて展開」したもの。`%TEMP%\rotracker-build` の下の .exe は `%TEMP%` の中にあるので「zip の中から開かれています」の案内が出て起動しない。

更新の確かめには、環境変数 `ROTRACKER_UPDATE_URL` で版の確認の先を差し替えられる（既定は `https://api.github.com/repos/rurute/ro-market-tracker/releases/latest`。差し替えたときだけ `http://` も許す）。ローカルの偽の Release で確かめる手順は `docs/windows-manual-checks.md` の「インストーラと更新（#5）」。

## 紹介ページ

検索から来た人向けの紹介ページ（https://rurute.github.io/ro-market-tracker/ ）は `site/` にある。ビルドは無い素の HTML で、`main` に入ると `.github/workflows/pages.yml` が GitHub Pages に公開する（リポジトリの Settings → Pages の Source は「GitHub Actions」）。`site/dashboard.png` は README と共用。アプリの使い方や仕様を変えたら、このページの説明も合わせる。

文章は、文節の切れ目でだけ改行する（CSS の `word-break: keep-all`）。文章を足したり変えたりしたら、次の印も入れる。忘れると、行が早く折り返したり、文節の途中で切れたりする。

- 文節の切れ目と「・」の後に `<wbr>`。「、」「。」と、残した空白の後には要らない
- 行の頭に来てほしくない空白は `&nbsp;`（`PC&nbsp;に`、`1000&nbsp;件`）
- 1 行に入らない長いファイル名は、ハイフンの後に `<wbr>`
- 閉じ括弧や「〜」の後で切りたくない語は `<span class="phrase">` で囲む（`<span class="phrase">「実行」を</span>`）

ページに載せるアプリの画面（`site/*-light.webp` と `*-dark.webp`）は、アプリの見た目を変えたら撮り直す。`python3 tests/browser/serve_fixture.py --port 8799 --many --mode tray` の作り物のデータだけを使い、手元の DB は写さない。ライトとダークの両方を、2 倍の解像度で撮って切り抜き、WebP（品質 86）にする。

| 画像 | 撮る画面 | 画面の大きさ | 切り抜く範囲（2 倍の画像での左, 上, 右, 下） |
|---|---|---|---|
| `hero` | 装備（レイディアントアビスグリーブ）の詳細 | 1000×820 | 48, 48, 1922, 1630 |
| `trend` | 同じ詳細 | 560×900 | 36, 960, 1052, 1672 |
| `filter` | 同じ詳細 | 560×900 | 16, 250, 1040, 478 |
| `price` | タイルの一覧 | 700×900 | 30, 272, 1342, 1192 |
| `keep` | 歯車の設定 | 700×560 | 40, 196, 1300, 520 |

## 開発（WSL）

WSL での開発用の使い方（`python3 -m rotracker`）。ふだん使うのは Windows アプリ（.exe）で、定期取得の登録も起動もアプリが自分で行う。

### 必要なもの

- WSL の Ubuntu と、システムの `python3`（3.12）
- PyYAML（`sudo apt install python3-yaml`。入っていれば不要）
- テストには、ほかに Pillow（`sudo apt install python3-pil`）と Node.js（`node --test` を使う）。CI は `requirements-dev.txt` の固定した版で動かす（pip があれば、venv で `pip install -r requirements-dev.txt` としてもよい）
- Chart.js は同梱（`rotracker/report_assets/chart.umd.min.js`、4.6.3）。グラフの表示にインターネット接続は要らない

### 起動と使い方

リポジトリ直下で `python3 -m rotracker serve`（`http://127.0.0.1:8765/`、127.0.0.1 だけで待ち受ける。Windows のブラウザでは `localhost` だと IPv6 を先に試して数秒待つことがあるので、127.0.0.1 で開く）。同じポートがすでに使われていると、`serve` はエラーで終わる。止めるには Ctrl-C。開発用の DB とログは、リポジトリの `data/` と `logs/` にできる（.exe のものとは別）。

- **アイテムの追加**: ヘッダーの検索欄に名前を入れて Enter（2 文字以上）。候補の「＋追加」を押すと追跡が始まり、必要なら取得してから詳細が出る。同じ語句の検索結果は 7 日間は控えから返し、公式には問い合わせない。
- **追跡をやめる**: タイルの「⋯」から「追跡をやめる」。データは残り、もう一度検索して追加すれば履歴ごと戻る。
- **自動停止**: 60 日間開かなかった（タイルや候補を押さなかった）アイテムは、自動で追跡を止める。停止中のタイルは薄く点線で出て、開けば再開する。
- `config.yaml` は、アイテムが 1 つも無いときの最初の 1 回だけ取り込む。取り込んだ後は読まないので、消してよい。書き間違いがあると、取り込まずに終了コード 2 で止まる。

```yaml
items:
  - id: 25865
    memo: 時間の宝石     # 任意。自分用のメモ
  - id: 470469
```

## コマンド

リポジトリ直下で実行する。

```bash
python3 -m rotracker serve    # ダッシュボードのサーバー（--port 8765）
python3 -m rotracker fetch    # 期限の来たアイテムを取得して保存する
```

`report`（HTML を作るコマンド）は廃止した。ダッシュボードは `serve` が配信する。

- 終了コード: 0 = 取得したアイテムがすべて成功（取得したものが無いときも 0）、1 = どれかの取得が失敗、2 = `config.yaml` の取り込みの誤り。ほかの取得や札の都合で見送ったアイテムは、成功にも失敗にも数えない（次の回で取得する）
- 取得の間隔:
  - 取引の速さから、アイテムごとに 3〜6 時間で次の期限を決める。取りこぼしの判定が出たときと、失敗したときは 3 時間後
  - `fetch` は 1 時間ごとに動き、期限が来たアイテムだけを取る（期限は開始時刻＋15 分と比べる。最後の試みから 6 時間たったものも期限とみなす）
  - 1 アイテムへの試みは、`fetch` も画面（開く・追加）も、最後の試みから 2 時間 45 分に 1 回まで
  - 公式への問い合わせ（取引・検索・カード）は、順番札を取った 1 つずつ。前の応答の終わりから 2 秒空ける。失敗したら 5 秒待って 1 回だけやり直す
  - 画面からの取得は札を最長 60 秒待ち、混んでいれば今あるデータを返す。`fetch` は最長 5 分待ち、待ちきれなければ見送る

## ダッシュボード

- 追跡中のアイテム（と停止中のアイテム）を、追加した順に出す。外したアイテムのデータは DB に残るので、追加し直せば履歴も戻る
- 画面はダッシュボード形式
  - 一番上: 取得の状態、最終確認（毎時の `fetch` が最後に動いた時刻）。取得の失敗や更新の停止（`fetch` が 2 時間を超えて動いていない、追跡中のアイテムが最後の成功＋間隔＋6 時間を過ぎても成功していない）があると赤、直近 7 日に欠落の可能性などがあると黄で出て、「取得の状態」の表が開く
  - タイル: アイテムごとに、直近の価格、7 日線・28 日線と 7 日前からの変化（±2% を超えたら ↑ / ↓、それ以外は →）、小さな推移の線（直近 14 日の 7 日線）、普段の価格帯のどこにいるか（普段の帯より下・帯の中・普段の帯より上）。装備は、いま選んでいる絞り込みも出す。取得に問題があるアイテムには ⚠
  - 詳細の一番下に、次の取得の予定を出す（そのアイテムを取る毎時の確認の時刻。最後の確認から 1 時間ごとに数える。確認が遅れているときは「まもなく取得」、停止中のアイテムと `fetch` が止まっているときは出さない）
  - タイルを押すと、下にそのアイテムの詳細が出る。選んでいるアイテムは URL（`#item-<ID>`）に入るので、再読み込みしても同じアイテムが開く
- 見方（詳細のチャートの右上で切り替える。タイルは変わらない）
  - 短期（既定）: 直近 14 日、3 日線と 7 日線
  - 中長期: 直近 90 日、7 日線と 28 日線
  - 線は「その日を含む直近 N 日の取引の中央値」（移動中央値）。窓の取引が 5 件未満の日は点を薄く描く。データがたまるまでは描かない。線の色は 3 日線・7 日線・28 日線で固定
- 詳細
  - 3 日線が 7 日線より何 % 上か下か
  - 数字のカード: 直近、7 日線、28 日線、普段の価格帯（直近 7 日の取引の 25〜75%）。値が無いときは、データがまだたまっていなければ「データ X 日分」、窓に取引が無ければ「データなし」
  - グラフ: 2 本の線、普段の価格帯（帯）、個々の取引（点）、下段に日別の取引件数。縦軸は外れ値に引っ張られないよう、取引の 2〜98% に余白を足した範囲。範囲の外の取引は上端・下端に三角で描く
  - 装備は精錬・エンチャ・超越・カードのボタンで絞り込める（何も選ばなければすべて）。絞り込みはアイテムごとに覚えていて、ほかのタイルに切り替えて戻っても残る（ページを開き直すと最初に戻る）。開いたときは最も件数の多い組み合わせが選ばれている
  - よく取引される組み合わせ（精錬値・エンチャント・超越段階）は、折りたたみの表で最大 8 行。行を押すとその組み合わせに絞り込む
- 数字は K（千）・M（百万）・G（十億）で、有効数字 3 桁（例: 380M = 3.8 億、1.27G = 12.7 億）。正確な値はグラフのツールチップで見られる

### カードとエンチャント

- スロットの名前が「カード」で終わるものをカード、それ以外をエンチャントとみなす
- カード付きの取引は、取り込んだときに一度だけ、そのカードの価格（取得を始めた時点から直近 7 日の中央値。無ければ取れた全件の中央値）を公式サイトで調べ、単価から引いた「カード除外価格」を保存する。後から計算し直さない。カードを抜く費用は数えない
- 線・要約・帯には、カードなしの取引は単価、カード付きはカード除外価格を使う。カード除外価格が無いカード付きの取引は、点（灰色）としてだけ出す
- カードの状態（`trades.card_status`）
  - `ok`: カード除外価格あり
  - `pending`: まだ調べていない。次の `fetch` で調べる
  - `fetch_failed`: 通信の失敗。次の `fetch` でもう一度調べる
  - `not_found`: 名前が完全に一致するアイテムが見つからない
  - `no_trades`: カードの取引履歴が無い
  - `invalid`: カードの価格が装備の単価以上
- カードの名前と ID は `card_items` に保存し、二度は検索しない。カードの価格調べは、前回から 2 時間 45 分以上たった `fetch` の回だけ行う。結果はログの `cards:` の行に出る（取得の終了コードには影響しない）

## 届かないとき

ブラウザで `http://127.0.0.1:8765/` が開けないときは、次を確かめる。

- Windows から `curl http://127.0.0.1:8765/` が通るか（PowerShell では `curl.exe`）。通らなければ、`%UserProfile%\.wslconfig` の `[wsl2]` に `localhostForwarding=true` があるか（無ければ足して `wsl --shutdown`）
- サーバーが動いているか（WSL で `ss -ltn | grep 8765`）。`logs/` の最新のログも見る

## データとログ

（WSL の開発の場合。Windows アプリのデータの場所は [README](../README.md) の「データの場所」を見る。）

- `data/market.db`: 追跡するアイテム（`items`）、取引（`trades`）、実行記録（`fetch_runs`・`job_runs`）、検索の控え（`search_cache`）、カードの名前と ID（`card_items`）。消さずに貯め続ける。前の版の DB は、開いたときに列が自動で追加される
- `logs/YYYY-MM-DD.log`: 実行ごとに、アイテムごとの受信件数・新規件数・飛ばした行数・取りこぼしの判定を記録する
- どれも git の管理外

## 取りこぼしの判定

応答がちょうど 1000 件のとき、応答の中で最も古い取引の時刻を、保存済みの最新の時刻と比べる。

- 応答の最古のほうが新しい → **欠落の可能性**。前回との間に抜けがあるかもしれない（ちょうど 1000 件増えただけの場合もある）。取得の間隔を短くするか、PC が長く止まっていなかったかを確認する
- 同じ → **境界があいまい**。その秒に、まったく同じ内容の取引が複数あった場合、少なく数えている可能性がある
- 古い → 重なりがあり、抜けはない

## テスト

```bash
python3 -m unittest discover -s tests -v
node --test tests/js/aggregate.test.mjs
```

テストは公式サイトに接続しない（`tests/fixtures/` の保存済みの応答を使う）。
