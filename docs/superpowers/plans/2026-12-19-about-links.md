# 設定パネルに、アプリの情報とリンクを足す Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 設定パネルの一番下に、作者・ライセンス・非公式の注意・データの出どころと、2 つのリンクを出す。

**Architecture:** 画面は行き先の名前だけを `POST /api/app/open-about` に送り、サーバーが決まった URL に直して `AppHooks.open_about` に渡す。`AppController` は今の `open_url`（`os.startfile`）で開く。更新の機能には依存しない。

**Tech Stack:** Python 標準ライブラリ、素の JavaScript、CSS

**Spec:** `docs/superpowers/specs/2026-12-19-about-links-design.md`

## Global Constraints

- 文言は設計書の「画面」のとおり（1 行目は `© 2026 rurute · MIT License`）
- 行き先は 2 つだけ: `github` → `https://github.com/rurute/ro-market-tracker`、`rotool` → `https://rotool.gungho.jp/item/`
- 3 列の中身、閉じた状態の画面、`serve` の表示（版だけ）、`__version__` は変えない
- 依存を足さない

## Review Focus

- 更新のダウンロード中（2 秒ごとに描き直す）に開くのに失敗 → 「開けませんでした」が残る（Task 2）
- サーバーが止まっている、500 が返る → 黙らずに「開けませんでした」が出る（Task 2）
- 失敗のあとパネルを閉じて開き直す → 表示が消えている（Task 2）
- 更新の機能が無い → それでも開ける（Task 1）
- `target` が配列などの文字列でない値 → 500 ではなく 400（Task 1）

---

### Task 1: 決まったページを開く API

**Files:** Modify `rotracker/server.py`、`rotracker/appcore.py`。Test `tests/test_server.py`、`tests/test_appcore.py`

**Interfaces:** Produces
- `server.ABOUT_URLS: dict[str, str]`（Global Constraints の 2 つ）
- `AppHooks.open_about: Callable[[str], bool] | None = None`（URL を受け取り、開けたら True）
- `AppController.open_about_page(url: str) -> bool`
- `POST /api/app/open-about`、本文 `{"target": "github" | "rotool"}` → 200 `{"ok": bool}`

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_server.py`（`test_app_show_and_open_dir_call_hooks` の後）:

```python
def about_hooks(self, ok=True):
    hooks = self.make_hooks()
    hooks.open_about = lambda url: self.calls.append(("about", url)) or ok
    return hooks

def test_open_about_opens_fixed_urls(self):
    self.restart(hooks=self.about_hooks())
    for target in ("github", "rotool"):
        self.assertEqual(self.post("/api/app/open-about", {"target": target}), (200, {"ok": True}))
    self.assertEqual(self.calls, [("about", "https://github.com/rurute/ro-market-tracker"),
                                  ("about", "https://rotool.gungho.jp/item/")])

def test_open_about_bad_target(self):
    self.restart(hooks=self.about_hooks())
    for body in ({}, {"target": "https://example.com/"}, {"target": []}, {"target": None}, {"target": 1}):
        self.assertEqual(self.post("/api/app/open-about", body)[0], 400, body)
    self.assertEqual(self.calls, [])

def test_open_about_requires_header(self):
    self.restart(hooks=self.about_hooks())
    self.assertEqual(self.json("POST", "/api/app/open-about", {"target": "github"})[0], 403)
    self.assertEqual(self.calls, [])

def test_open_about_failure(self):
    self.restart(hooks=self.about_hooks(ok=False))
    self.assertEqual(self.post("/api/app/open-about", {"target": "github"}), (200, {"ok": False}))

def test_open_about_without_hooks(self):
    self.assertEqual(self.post("/api/app/open-about", {"target": "github"})[0], 404)
```

`tests/test_appcore.py`: `test_install_update_without_updater` のあるクラスに、更新の機能が無いコントローラー（`self.ctl()`）で足す。

```python
def test_open_about_without_updater(self):
    c = self.ctl()
    urls = []
    c.open_url = urls.append
    self.assertTrue(c.hooks().open_about("https://example.com/a"))
    self.assertEqual(urls, ["https://example.com/a"])

def test_open_about_error_is_false(self):
    c = self.ctl()
    c.open_url = mock.Mock(side_effect=OSError("no handler"))
    with self.assertLogs("rotracker", "WARNING"):
        self.assertFalse(c.hooks().open_about("https://example.com/a"))

def test_open_about_without_opener(self):
    self.assertFalse(self.ctl().hooks().open_about("https://example.com/a"))
```

- [ ] **Step 2:** `python3 -m unittest tests.test_server tests.test_appcore` → 新しいテストが FAIL
- [ ] **Step 3:** 実装する
  - `server.py`: `_post` に経路を足す。順番は、ヘッダーの確認 → フックが無ければ 404 → `isinstance(target, str)` と `ABOUT_URLS` の確認（400、`"target is invalid"`）→ フックを呼ぶ。
  - `appcore.py`: `open_about_page` は `open_url` が None なら False、例外なら警告をログに残して False。`hooks()` で updater の有無に関係なく渡す。`open_release_page` の動きは変えない。
- [ ] **Step 4:** `python3 -m unittest discover -s tests` → すべて PASS
- [ ] **Step 5:** commit `設定パネルのリンク: 決まったページを開く API`

### Task 2: パネルの表示

**Files:** Modify `rotracker/report_assets/report.js`、`rotracker/report_assets/report.css`、`tests/browser/serve_fixture.py`、`docs/windows-manual-checks.md`

**Interfaces:** Consumes Task 1 の `AppHooks.open_about` と `POST /api/app/open-about`

- [ ] **Step 1:** `serve_fixture.py` の `fake_hooks` に `open_about` を足す。呼ばれたら `open-about requested: <url>` を出して True を返す。`--fail-open`（`--mode` と一緒に使う）を付けると False を返す。先頭の使い方の説明にも足す。
- [ ] **Step 2:** `report.js`
  - `T` に文言を足す: `openGithub: "GitHub のページを開く"`、`openRotool: "RO 公式ツールを開く"`、`openFailed: "開けませんでした"`。文章の 3 行は定数 `ABOUT_LINES` にする。
  - `settings` に `openFailed: false` と `openSeq: 0` を足す。`toggleSettings` で `error` と同じ所で `openFailed` を false に戻し、`openSeq` を 1 増やす。
  - `async function openAbout(target)`: `openSeq` を 1 増やして控え、`openFailed` を false にして描き直す → `api("/api/app/open-about", { method: "POST", body: { target } })` → 例外、`!r.ok`、`r.body.ok !== true` のどれかなら true にして描き直す。応答のときに `openSeq` が控えた番号と違えば何もしない（閉じた、開き直した、別のボタンを押した、のどれでも古い結果を出さない）。
  - `renderSettings`: 警告と `settings.error` の後、一番最後に `<section class="about">` を足す。中身は `ABOUT_LINES`（`muted`）、ボタン 2 つの行（`srow urow`、`btn`）、`openFailed` のときだけ `state err` の `● 開けませんでした`。`info.available` が false のときは出さない。
- [ ] **Step 3:** `report.css`: `#settings .about` に上の区切り線（`1px solid var(--line)`）と余白を付ける。文字は `.snote` と同じ 13px。
- [ ] **Step 4: ブラウザで確かめる**（`playwright-cli` スキル）

| 起動 | 確かめること |
| --- | --- |
| `serve_fixture.py --mode tray` | 文言と並びが設計書どおり。2 つのボタンで、サーバーの出力にそれぞれの URL が出る。エラーは出ない。パネルを閉じると何も残らない |
| 同じ、幅 400px | ボタンが折り返し、横にはみ出さない |
| `--mode tray --fail-open --update downloading` | 「開けませんでした」が 5 秒後も残る。パネルを閉じて開き直すと消える |
| `--mode tray` で開いてからサーバーを止め、ボタンを押す | 「開けませんでした」が出る |
| `--mode` なし | 今と同じく版だけ |

- [ ] **Step 5:** `docs/windows-manual-checks.md` の最後に節「設定パネルのリンク」を足す: インストーラ版と zip 版の両方で、2 つのボタンが普段のブラウザで正しいページを開く。窓の中のページは移らない。
- [ ] **Step 6:** `python3 -m unittest discover -s tests` → すべて PASS。commit `設定パネルの一番下に、アプリの情報とリンクを出す`

## レビューの記録

2026-12-19、別の Claude のエージェントが、設計書とコードに照らしてレビューした（1 回）。D 1 件、S 1 件、H 0 件。どちらも採用して反映した。

- D1 幅 480px ではボタンが 1 行に収まり、折り返しを確かめられない → 400px にした。
- S1 古い応答が後の表示を上書きしうる → 通し番号 `openSeq` で防ぐ。
