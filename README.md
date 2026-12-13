# RO 相場トラッカー

ラグナロクオンライン（日本版）の RO 公式ツール（https://rotool.gungho.jp/item/ ）から、指定したアイテムの露店取引の履歴を定期的に取得して SQLite に貯め、価格推移のグラフ（HTML）を作る。売り時・買い時の判断用。

公式ツールはアイテムごとに直近 1000 件しか返さない（取引の多いアイテムで約 10〜14 日分）。古い取引は消えていくので、定期的に取って貯める。

設計: `docs/superpowers/specs/2026-12-13-ro-market-tracker-design.md`

## 必要なもの

- WSL の Ubuntu と、システムの `python3`（3.12）
- PyYAML（`sudo apt install python3-yaml`。入っていれば不要）
- グラフの表示にはインターネット接続（Chart.js を CDN から読む）

## アイテムの指定（`config.yaml`）

```yaml
items:
  - id: 25865
    memo: 時間の宝石     # 任意。自分用のメモ
  - id: 470469
```

ID は公式ツールのアイテムページの URL（`https://rotool.gungho.jp/item/<ID>/0/`）から取る。書き間違い（ID が数字でない、重複など）があると、何も取得せずに終了コード 2 で止まる。

## コマンド

リポジトリ直下で実行する。

```bash
python3 -m rotracker fetch    # 取得して保存し、最後にレポートも作り直す
python3 -m rotracker report   # レポートだけ作り直す
```

- 終了コード: 0 = 全アイテム成功、1 = どれかのアイテムで取得失敗、2 = 設定ファイルの誤り
- アイテムの間は 2 秒空ける。失敗したら 5 秒待って 1 回だけやり直す

## レポート

`out/report.html` をブラウザで開く。Windows からは次のパスで開ける。

```
\\wsl$\Ubuntu\home\rurute\workspaces\ro-market-tracker\out\report.html
```

- 先頭に、アイテムごとの最終成功時刻と、直近 7 日の問題（取得失敗・欠落の可能性・境界があいまい）が出る
- 期間（14 日・30 日・90 日・全期間）を切り替えられる
- 装備は精錬値・カードの有無・超越段階で絞り込める（何も選ばなければすべて）
- グラフは、日別の中央値（線）、最低〜最高（帯）、個々の取引（点）、下段に日別の取引件数

## 定期実行（Windows タスクスケジューラ）

登録（3 時間ごと。PC が止まっていて実行できなかった回は、起動後にすぐ実行する）:

```bash
powershell.exe -ExecutionPolicy Bypass -File scripts/register-task.ps1
# 間隔を変える: ... -File scripts/register-task.ps1 -IntervalHours 6
```

タスク名は `RO market tracker`。実行のたびにコンソールの窓が一瞬出る。

解除:

```powershell
Unregister-ScheduledTask -TaskName "RO market tracker" -Confirm:$false
```

## データとログ

- `data/market.db`: 取引（`trades`）と実行記録（`fetch_runs`）。消さずに貯め続ける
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

## 注意

取得したデータやグラフは個人利用にとどめる（公式ツールのサイトポリシーにより、コンテンツの権利は運営会社にある）。
