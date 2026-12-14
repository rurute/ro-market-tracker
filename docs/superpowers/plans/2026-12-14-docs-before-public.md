# public にする前のドキュメントの整理 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** README を友人向けに絞り、開発の話を `docs/development.md` へ移し、MIT の LICENSE を足す（#7）。

**Architecture:** 文書の移し替えが中心。コードの変更は `packaging/collect_licenses.py` に 1 行（配布物の `LICENSES\` に自分のライセンス文を入れる）だけ。

**Tech Stack:** Markdown、Python 3.12（WSL でテスト）、Windows のビルドは GitHub Actions。

**Spec:** `docs/superpowers/specs/2026-12-14-docs-before-public-design.md`

## Global Constraints

- 文体: README と `docs/development.md` は既存の README と同じ常体（「〜する」「〜できる」、短い文）。`はじめに.txt` とリリースノートはです・ます調のまま。
- `packaging/はじめに.txt` は UTF-8 BOM・CRLF を保つ。
- Releases の最新版のリンク: `https://github.com/rurute/ro-market-tracker/releases/latest`
- 注意の文（README・`はじめに.txt` とも同じ趣旨）: 非公式のツールで、ガンホー・オンライン・エンターテイメントとは関係がない。取得したデータやグラフは個人利用にとどめる（公式ツールのサイトポリシーにより、コンテンツの権利は運営会社にある）。
- LICENSE の著作権の行: `Copyright (c) 2026 rurute`
- README から消す内容は、必ず `docs/development.md` に移す（落とさない）。

## Review Focus

1. README から外した節が `docs/development.md` に全部あるか（節単位で突き合わせる）。
2. README の中のリンク（Releases、`docs/development.md`、LICENSE、画像）が、GitHub 上で切れないか（相対パス）。
3. スクリーンショットに実データが写っていないか（`serve_fixture.py` の作り物のデータだけ）。
4. `はじめに.txt` の BOM と CRLF が壊れていないか。
5. 配布物の `LICENSES\` に自分のライセンス文が入るか（CI のビルドで確かめる）。

---

### Task 1: LICENSE と配布物のライセンス文

**Files:**
- Create: `LICENSE`
- Modify: `packaging/collect_licenses.py`（`extras` に 1 項目）、`packaging/はじめに.txt`（「■ ライセンス」の節）

- [ ] **Step 1:** `LICENSE` を MIT の標準の文で作る。著作権の行は `Copyright (c) 2026 rurute`。
- [ ] **Step 2:** `collect_licenses.py` の `extras` に `"ro-market-tracker.txt": HERE.parent / "LICENSE"` を足す。docstring の「plus python.txt, ...」の列挙にも `ro-market-tracker.txt` を足す。
- [ ] **Step 3:** `はじめに.txt` の「■ ライセンス」を「このアプリは MIT ライセンスです（LICENSES\ro-market-tracker.txt）。同梱しているソフトのライセンス文も、LICENSES フォルダにあります。」の趣旨に直す。
- [ ] **Step 4:** 確かめる: `python3 -m py_compile packaging/collect_licenses.py`、`head -c3 packaging/はじめに.txt | xxd`（`efbbbf`）、`file packaging/はじめに.txt`（CRLF）。
- [ ] **Step 5:** commit。

### Task 2: README を友人向けにし、開発の話を `docs/development.md` へ

**Files:**
- Create: `docs/development.md`、`docs/images/dashboard.png`
- Modify: `README.md`

- [ ] **Step 1:** スクリーンショットを撮る: `python3 tests/browser/serve_fixture.py --port 8799`（引数は `--help` で確かめる）を起動し、`playwright-cli` で 1280 幅のダッシュボード（タイルと 1 つのアイテムの詳細が見える状態）を撮り、`docs/images/dashboard.png` に保存する。サーバーは PID で止める。画像を見て、作り物のデータだけであることを確かめる。
- [ ] **Step 2:** `docs/development.md` を作る。今の README の次の節を、中身を落とさずに移す: 「ビルド」、「開発（WSL）」（必要なもの・起動と使い方）、「コマンド」、「ダッシュボード」（カードとエンチャントを含む）、「届かないとき」、「データとログ」、「取りこぼしの判定」、「テスト」。冒頭に、README の設計への 1 行（`docs/superpowers/specs/2026-12-13-ro-market-tracker-design.md`）、`docs/superpowers/` は設計と計画の記録であること、Windows での手の確認は `docs/windows-manual-checks.md` であることを書く。README の「Windows アプリとして使う」から開発寄りの細目（例: 更新の確認先の URL、setup のログの場所）は、README に残すか移すかを選び、どちらかに必ず残す。
- [ ] **Step 3:** README を書き直す（目安 60〜80 行）。順に: 題と一言の説明（公式ツールから露店の取引履歴を定期的に取って貯め、価格推移を見る Windows アプリ）、スクリーンショット（`docs/images/dashboard.png`）、ダウンロード（Releases の最新版、setup がおすすめ・zip も可）、入れ方（SmartScreen）、使い方（アイテムの追加、取得のモードの表、PC の起動時に開く）、更新（自動で入れ替わる、zip のとき）、データの場所・アンインストール・zip からの移り方、困ったとき、注意（Global Constraints の文）、ライセンス（コードは MIT・`LICENSE`、データは注意のとおり）、開発する人へ（`docs/development.md`）。
- [ ] **Step 4:** 突き合わせる: 今の README（`git show HEAD:README.md`）の各節・各箇条が、新しい README か `docs/development.md` のどちらかにあることを、節ごとに確かめる。README の相対リンクのファイルがあることを `ls` で確かめる。
- [ ] **Step 5:** commit。

### Task 3: `はじめに.txt` とリリースノートを README と揃える

**Files:**
- Modify: `packaging/はじめに.txt`、`packaging/release-notes.md`

- [ ] **Step 1:** `はじめに.txt` の「Discord に貼る案内文の例」の `ダウンロード: <ここにリンク>` を Releases の最新版のリンクにする。末尾（ライセンスの前）に「■ 注意」として Global Constraints の注意の文を足す（です・ます調）。ほかに README と食い違う所があれば文言だけ直す。
- [ ] **Step 2:** `release-notes.md` の末尾に、注意の文を 1 行で足す（非公式・データは個人利用）。
- [ ] **Step 3:** 確かめる: BOM と CRLF（Task 1 の Step 4 と同じ）、`python3 -m unittest discover -s tests`（`test_make_zip` などが通る）。
- [ ] **Step 4:** commit。push して `build-windows` を「Run workflow」し、Artifacts の zip に `LICENSES/ro-market-tracker.txt` と新しい `はじめに.txt` があることを確かめる。
