# RO Market Tracker

ラグナロクオンラインの露店の取引履歴を定期的に取得して貯め、価格の推移を見せる Windows アプリ（Python 3.12）。公開リポジトリ。

- 仕様・ビルド・開発の手順: `docs/development.md`（詳細はここが正）
- 機能ごとの設計と計画の記録: `docs/superpowers/`（古いものには、今は使っていない手順も残っている）

## テスト

```bash
python3 -m unittest discover -s tests
node --test tests/js/*.mjs
```

テストは公式サイトに接続しない。新しいテストも `tests/fixtures/` の応答を使う。

## 守ること

- 公式サイトへの問い合わせの間隔や回数の制限（`docs/development.md` の「取得の間隔」）を緩めない。変える必要があれば、先に確認を取る。
- 公開リポジトリなので、取得した実データ、個人の情報、秘密の値を commit しない。
- リリースの公開（タグの push と、下書きの Release の Publish）は、人の指示なしに行わない。公開すると利用者に自動更新が届く。
- 使い方や仕様を変えたら、同じ PR で `README.md`・`docs/development.md`・`site/`（紹介ページ）の説明も合わせる。
- 資料が実際と違っていたら、気づいた PR で直す。
- このファイルは 40 行以内に保つ。書くのは、知らないと間違える決まりだけ。詳細は `docs/` に書いてここから指し、足すときは要らなくなった行を消す。

## Linux / WSL では確かめられないこと

窓、トレイ、タスクスケジューラ、スタートアップ、インストーラ、自動更新、.exe のビルド。
変更したら `docs/windows-manual-checks.md` の該当する項目を PR に書き、確かめていないことは「未確認」と明記する。

## spec / plan のレビュー

Codex ではなく、経緯を知らない新しい Claude のサブエージェントに頼む（グローバルの `cross-model-spec-plan-review` の代わり）。進め方と記録の残し方は同じ。
