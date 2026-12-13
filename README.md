# RO 相場トラッカー

RO 公式ツールの露店取引履歴を定期的に取得して SQLite に貯め、価格推移の HTML を作る。

```bash
python3 -m rotracker fetch    # 取得
python3 -m rotracker report   # レポートだけ作り直す
python3 -m unittest discover -s tests -v
```
