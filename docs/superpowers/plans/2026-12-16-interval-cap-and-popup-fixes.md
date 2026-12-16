# 取得間隔の上限・ポップアップの直し・落ちるテスト Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** #30、#27 の 2・3、#28 を 1 つの PR で直す。

**Architecture:** 期限の判断は `schedule.py` の純粋な関数に置き、`items.due_items` が `last_attempt_at` を渡す。画面は CSS 1 行と `renderDetail` の `aria-label`。テストは待ち方だけを変える。

**Tech Stack:** Python 標準ライブラリ（unittest、sqlite3）、素の JavaScript / CSS

**Spec:** `docs/superpowers/specs/2026-12-16-interval-cap-and-popup-fixes-design.md`

## Global Constraints

- `MAX_INTERVAL_H = 6`、`MIN_INTERVAL_H = 3`、`DUE_SLACK` は 15 分のまま
- DB の書き換えをしない。`rotracker/slot.py` を変えない
- `state.notice` に触れない（#33）

## Review Focus

- 更新前の `next_due_at`（24 時間後）が残るアイテム → 最後の試みから 6 時間で取る（Task 1）
- 失敗した直後のアイテム（最後の成功は古い）→ すぐではなく 3 時間後（Task 1）
- 一度も試していないが `next_due_at` があるアイテム → `next_due_at` に従う（Task 1）
- 検索から開いて返事を待つ間と、ポップアップを閉じたあとに、前のアイテム名が残らない（Task 2）

---

### Task 1: 上限 6 時間（#30）

**Files:** Modify `rotracker/schedule.py`、`rotracker/items.py`（`due_items`）、`README.md:43`、`packaging/はじめに.txt:26`、`docs/development.md:72-73`、`rotracker/report_assets/report.js:76`。Test `tests/test_schedule.py`、`tests/test_items.py`、`tests/test_acquire.py`

**Interfaces:** Produces `is_due(next_due_at, run_start, last_attempt_at=None) -> bool`

- [ ] **Step 1: 失敗するテストを書く**

`test_next_interval` の 24 を 6 に、9 になる例（100 件 / 3 時間）を 4.5 になる例（200 件 / 3 時間）に変える。`test_schedule.py` に足す（`T` は 12:00）:

```python
def test_is_due_caps_an_old_long_interval(self):
    late = "2026-12-14T06:00:00"
    self.assertTrue(is_due(late, T, "2026-12-13T06:15:00"))
    self.assertFalse(is_due(late, T, "2026-12-13T06:15:01"))
    self.assertFalse(is_due(late, T, None))
    self.assertTrue(is_due(None, T, "2026-12-13T11:00:00"))

def test_is_due_after_a_failure_waits_for_the_retry_time(self):
    self.assertFalse(is_due("2026-12-13T14:00:00", T, "2026-12-13T11:00:00"))
```

`test_items.py` に `test_due_items_caps_by_last_attempt`: `next_due_at='2026-12-14T06:00:00'` で、`last_attempt_at` が 06:00 のアイテムは入り、11:00 のアイテムは入らない。11:00 のほうは `last_success_at='2026-12-12T00:00:00'` も入れる。

- [ ] **Step 2:** `python3 -m unittest tests.test_schedule tests.test_items` → 新しいテストが FAIL
- [ ] **Step 3:** `MAX_INTERVAL_H = 6` にし、`is_due` と `due_items` を Interfaces のとおりにする。文言 4 か所を「3〜6 時間」にし、`docs/development.md` の期限の行に「最後の試みから 6 時間たったものも期限とみなす」を足す
- [ ] **Step 4:** `python3 -m unittest discover -s tests` → OK（間隔 9 時間を期待する `tests/test_acquire.py` の 3 か所を上限 6 の値に直す: 123-124 行は `6.0` と `2026-12-13T21:00:00`、136 行は `6.0`、153 行は `(6.0, "2026-12-13T18:00:00")`）。`grep -rn "3〜24" README.md packaging docs/development.md rotracker` → 0 件
- [ ] **Step 5:** commit

### Task 2: ポップアップ（#27 の 2・3）

**Files:** Modify `rotracker/report_assets/report.css`、`rotracker/report_assets/report.js`（`renderDetail`）

ブラウザの自動テストは無いので、`tests/browser/serve_fixture.py --many` と playwright-cli で確かめる。

- [ ] **Step 1:** 直す前に、幅 1100px・スクロールバーが幅をとる状態で、ポップアップを開く前と開いた後の先頭タイルの `getBoundingClientRect()` を測り、変わることを見る
- [ ] **Step 2:** CSS に `html { scrollbar-gutter: stable; }` を足す。`renderDetail` の 3 つの分岐（待ち・閉じ・表示）で `box` の `aria-label` を `T.updating`・外す・`m.item.name` にする
- [ ] **Step 3:** 同じ測り方で、開く前・開いた後・閉じた後が同じ値になる。`aria-label` は、表示中はアイテム名、閉じたら null。待ちの分岐は、ページを開いたあとに別の口（`POST /api/items`）で追加したアイテムを、読み直さずに検索から開いて確かめる（`--delay 3`。返事まで「更新中…」、返事のあとアイテム名）。スクリーンショットで見た目も確かめる
- [ ] **Step 4:** commit

### Task 3: 落ちるテスト（#28）

**Files:** Modify `tests/test_slot.py`（`test_renewal_extends_item_lock`）

- [ ] **Step 1:** `self.slot("a", lease=10.0)` にし、`time.sleep(0.35)` を、`fetching_until > first` かつ `a.expires_at() > first` になるまで 0.01 秒おきに最長 5 秒待つループにする。両方見るのは、スレッドが DB に書いたあとで `_expires` を変えるため。assert は今のまま残す
- [ ] **Step 2:** `for i in $(seq 20); do python3 -m unittest tests.test_slot.SlotTest.test_renewal_extends_item_lock || break; done` を、全コアに負荷をかけながら流す → 20 回 OK
- [ ] **Step 3:** 延長を止めると落ちることを、`_start_renewal` を一時的に無効にして確かめ、戻す
- [ ] **Step 4:** commit

## レビュー記録

2026-12-16、fresh な Claude サブエージェントが設計書と計画を 1 回レビューした。

- D（直した）: 上限 6 で壊れる `test_acquire.py` の期待値が 1 か所しか書かれていなかった → 3 か所を列挙
- D（直した）: 「更新中…」の分岐を通らない確かめ方だった → 通る手順に変更
- S（受け入れ）: ポップアップ中、右端のスクロールバー幅だけ暗くならない → 会話で HUMAN に伝えたうえで承認済み。設計書に明記
