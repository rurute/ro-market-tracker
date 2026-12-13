# Windows アプリのビルドを GitHub Actions に移す 設計（短い版）

日付: 2026-12-13。前提: `2026-12-13-windows-app-design.md`。

## 目的
手元の Windows に Python を置かず、管理もしないで、`ROMarketTracker-<版>.zip` を作りたい（ユーザーの希望）。Python の版はリポジトリ（`requirements-windows.txt` とワークフロー）だけで決める。

## 方式
| 案 | トレードオフ |
|---|---|
| uv を使い捨てにして手元でビルド | PC に何も残らない。ビルドのたびに 100 MB 前後を落とす。Actions に移るまでのつなぎにしかならない |
| **GitHub Actions（採用）** | PC には何も来ない。repo を GitHub に置く必要がある（まず private）。Releases が配布先・次の回の更新の確認の問い合わせ先になる |

ユーザーは Actions を選んだ。repo は private で作り、public にするのは利用規約などを確かめてから決める（ユーザーの決定）。private の無料枠（Windows で月約 1,200 分）に収まる。

## 決まっていること
- `.github/workflows/build-windows.yml`: `v*` のタグの push と手での実行（`workflow_dispatch`）で動く。`windows-latest`、`actions/setup-python` で 3.12。
  1. テストを Windows で通す（`python -m unittest discover -s tests`）。
  2. タグのときは、タグ（`v` を除く）と `rotracker.__version__` が一致しなければ止める。
  3. `scripts/build-windows.ps1 -PythonExe <setup-python の python>` でビルドする。
  4. zip を成果物（artifact）として保存する。
  5. タグのときは、そのタグで GitHub Release を作り zip を添付する（`gh release create`）。
- `build-windows.ps1` に `-PythonExe`（既定は今の `py -3.12`）を足す。
- zip は `Compress-Archive` をやめ、Python の `zipfile` で作る（`packaging/make_zip.py`）。理由: PowerShell 5.1 の `Compress-Archive` は日本語のファイル名（`はじめに.txt`）をシステムのコードページで書くので、英語の Windows のランナーで作ると化ける。`zipfile` は UTF-8 の印を付けて書く。※ Claude の判断。
- README の「ビルド」を、Actions で作る手順に書き換え、Windows に Python を入れる手順を消す。`docs/windows-manual-checks.md` の準備も同じく。

## 非ゴール
repo の公開、コード署名、更新の確認の機能（次の回）。
