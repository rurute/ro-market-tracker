# 画面に次の取得予定を出す Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** #31。止まっているのか、次の時刻を待っているだけなのかを画面で見分けられるようにする。

**Architecture:** 期限の計算を `schedule.due_at` に切り出し、`is_due` と `item_payload` の両方で使う。画面は応答の `next_fetch` を文言にするだけ。

**Tech Stack:** Python 標準ライブラリ、素の JavaScript

**Spec:** `docs/superpowers/specs/2026-12-16-next-fetch-time-design.md`

## Global Constraints

- 文言は設計書のとおり。取得のタイミングと警告の条件は変えない

## Review Focus

- 開く・追加の応答だけが新しく、画面の `generated_at` が古い → 過ぎた予定を「ごろ」と出さない（サーバーで決める。Task 1）
- 日付をまたぐ予定 → 日付も出す（Task 2）
- 定期実行の停止中 → 予定を出さない（Task 2）
- 追加中でまだサーバーに無いアイテム（`next_fetch` が無い）→ 見出しもポップアップも壊れない（Task 2）

---

### Task 1: 応答に `next_fetch` を足す

**Files:** Modify `rotracker/schedule.py`、`rotracker/dashboard.py`。Test `tests/test_schedule.py`、`tests/test_dashboard.py`

**Interfaces:** Produces `due_at(next_due_at, last_attempt_at) -> str | None`（ISO、秒まで）、応答の `next_fetch: null | {"at": str | null}`

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_due_at(self):
    self.assertIsNone(due_at(None, T))
    self.assertEqual(due_at("2026-12-13T14:00:00", None), "2026-12-13T14:00:00")
    self.assertEqual(due_at("2026-12-13T14:00:00", "2026-12-13T11:00:00"), "2026-12-13T14:00:00")
    self.assertEqual(due_at("2026-12-14T11:00:00", "2026-12-13T11:00:00"), "2026-12-13T17:00:00")
```

`test_dashboard.py` の `test_next_fetch`（NOW は 12:00）: 期限 14:00 → `{"at": "2026-12-13T14:00:00"}`。期限が翌日 11:00・最後の試み 11:00 → 17:00。期限 12:00 ちょうどと NULL → `{"at": None}`。停止中 → `None`。`fetch_mode="manual"` → `None`、`"tray"` → 値あり。

- [ ] **Step 2:** 2 つのテストファイルを流す → FAIL
- [ ] **Step 3:** `due_at` を作り、`is_due` から使う。`item_payload` に `next_fetch` を足す
- [ ] **Step 4:** `python3 -m unittest discover -s tests` → OK
- [ ] **Step 5:** commit

### Task 2: 画面

**Files:** Modify `rotracker/report_assets/report.js`（`renderTop`、`renderDetail`）、`docs/development.md:82`、`docs/windows-manual-checks.md:18`、`tests/browser/serve_fixture.py`（必要なら）

**Interfaces:** Consumes `next_fetch`。Produces `nextFetchText(next) -> string | null`（「次の取得 …」の全体。出さないときは null）

- [ ] **Step 1:** `nextFetchText` を作り、見出しとポップアップの下で使う。見出しの「最終更新」を「最終確認」にする
- [ ] **Step 2:** 文書 2 か所の「最終更新」を「最終確認」に直し、次の取得予定にも触れる
- [ ] **Step 3:** `serve_fixture.py`（NOW は 12/13 12:00、取得は 11:30）と playwright-cli で確かめる
  - 既定: 見出し「最終確認 12/13 11:30 ・ 次の取得 14:30 ごろ」、ポップアップに同じ予定。停止中のトリスカードのポップアップには無し
  - `--overdue`: 見出しが「次の確認のとき（1 時間以内）」
  - `--mode manual` と `--all-paused`: 予定なし
  - `/api/dashboard` の応答を書き換えて: `job_stale: true` → 予定なし。`at: "2026-12-14T01:00:00"` → 「12/14 01:00 ごろ」。`next_fetch` を消す → 例外なし
- [ ] **Step 4:** テスト全部を流して commit
