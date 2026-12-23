# 論文原稿 / Paper draft

`build.sh` は `build/desync/` の実行結果を集計し、表・本文中の数値・図を作り直して `build/paper/main.pdf` を出す。`--no-collect` を付けると、コミット済みの TSV（`docs/results/desync/`）だけから作る。

| ファイル | 中身 |
| --- | --- |
| `main.tex` | 概要、導入、関連研究、限界、結論 |
| `theory.tex` | モデル、フロー等価の定理、分割の定理、周期の下界、分割と制御最小化の手順 |
| `flow.tex` | 実装、制約、サインオフ、独立検査 |
| `evaluation.tex` | 評価 |
| `tables.py` / `figures.py` | TSV から `tables/`、`numbers.tex`、`figures/` を生成 |

本文中の数値は `numbers.tex` のマクロだけを使う。手で書き込まない。

## 投稿前に確かめること

次の文献は全文を読めていない（作業環境から配布元に届かなかった）。書いてある内容は検索結果の要旨の範囲に留めたので、原文と突き合わせる。

- [ ] Davare ほか DAC 2004（クラスタ化と separation analysis）: 提案との差が最も問題になる
- [ ] Law ほか TCAD 2008（制御網の最適化）: 目的関数と制約の違いを原文で確認
- [ ] Cortadella ほか TCAD 2006: 非重複ラッチ制御と周期解析の記述
- [ ] Wang ほか TVLSI 2024: 使用ツール、対象 RTL、評価条件
- [ ] Zhang ほか ASYNC 2018（Edge）: 2 ページの発表なので、詳しい後続論文があれば差し替える

書誌（著者・題名・ページ・DOI）は、Davare、Zhang、Paykin、Yak の 4 件を 2026-12-23 に検索で確認した。

ほかに残る作業: 著者名、謝辞、投稿先の様式。
