# async-eda — 束データ方式の非同期 EDA ツール（個人プロジェクト）

同期 Verilog RTL を入力に、FF 群を click 素子などのハンドシェイク制御＋遅延線に置き換えた
束データ（bundled-data）方式の非同期ネットリストと、Innovus / OpenROAD(OpenSTA) 用の SDC を出す。
計画は `docs/非同期EDAツール 開発計画書.md`、方式の決定は `docs/束データ方式 決定メモ.md` を正とする。
文献は `~/research/async-bundled-data-eda/`（map.md が目次）。

## 処理段

1. 領域分割 — FF のグループ化と領域間データ依存グラフ（`src/async_eda/netlist.py` が入口）
2. 制御挿入 — click 制御＋遅延線、合流/分岐に C 素子
3. 制約生成 — ループ切断・擬似クロック・max/min delay の SDC
4. 遅延合わせ — STA レポートを読み遅延線段数を反復調整
5. 検証 — 同期版とのフロー等価シミュ、デッドロック検査、SDF シミュ

## ディレクトリ

```
src/async_eda/   パッケージ本体（netlist.py: Yosys JSON ローダ、flowcheck.py: 同期版とのフロー等価比較）
                 任意の依存を扱う汎用エンジン: convert.py（CLI）、regions.py（正規化・依存グラフ・分割）、granularity.py（周期の下界と
                 timed 分割）、desync.py（制御網の生成）、minimize.py（比較器と遅延線の削減）、certify.py（出力 Verilog の独立検査）、
                 marked_graph.py（最長路・最大閉路比）、testbench.py（同期版との比較用ベンチ）
cells/           click 制御・遅延線のシミュ用振る舞いモデル（# 遅延つき）
cells/sky130hd/  同じポートで sky130_fd_sc_hd のセルを直接置いた合成・配置配線用
backend/sky130hd/ ORFS（OpenROAD）で回す設定とスクリプト。flow.py が通しの入口
backend/desync/  汎用エンジンの配置配線〜サインオフ（sky130hd / gf180）。flow.py が 1 設計、batch.py がまとめ実行、
                 lec.py 等価検証、gatesim.py SDF シミュと電力、faults.py 故障注入、explore.py 分割探索、report.py 集計
benchmarks/      評価用 RTL と、最小化を SMT の下界と比べる optimality.py、領域選択を全列挙と比べる partition_optimality.py
tests/           unittest（pytest でも回る）。iverilog でのフロー等価シミュを含む
examples/        入力 RTL の例と手書き参照設計。<名前>.v が同期版、<名前>_async.v が非同期版、
                 tb_<名前>.v が両方を回すテストベンチ（-DASYNC で非同期版）、<名前>_async.sdc が手書き SDC
docs/            計画書・決定メモ。docs/paper が論文原稿（build.sh で build/paper/main.pdf）、docs/results が集計 TSV、
                 docs/explainer が動く図つきの解説ページ（build.py で build/explainer/index.html）
build/           生成物（Yosys JSON・シミュ・合成）。git 管理外
```

## テストと実行

```sh
cd ~/dev/personal/async-eda
PYTHONPATH=src /usr/bin/python3 -m unittest discover -s tests -v
PYTHONPATH=src /usr/bin/python3 -m async_eda pipe3 examples/pipe3/pipe3.v --out build/pipe3.json
```

- `python3` は PATH 上で pptx 用 venv を指すことがあるので `/usr/bin/python3` を使う。pytest は未導入（unittest で足りる）
- yosys / iverilog / verilator は `~/.local/bin`（yosys は YoWASP 版 0.68）
- 生成物は必ず `build/` へ。`/tmp` に出さない
- OpenROAD・OpenSTA は Docker イメージ `openroad/orfs:26Q4-192-g0b5664359`（ORFS、sky130hd 入り）の中で動かす。
  `backend/sky130hd/orfs.sh <コマンド>` がリポジトリを `/work` に載せて走らせる
- 配置配線〜SDF シミュの通し: `/usr/bin/python3 backend/sky130hd/flow.py pipe3`（fifo4 も可。`--variant 名 --params "N12 4"` で遅延線の段数を変えた版）
- ゲートレベルシミュのセルモデルは `~/tools/oss-cad-suite/examples/eqy/spm/{sky130_fd_sc_hd,primitives}.v`（環境変数 `SKY130_MODELS` で替えられる）

- 任意 RTL の変換: `PYTHONPATH=src /usr/bin/python3 -m async_eda.convert <top> <files> --out build/convert/<top> --check`
- 汎用エンジンの評価: `/usr/bin/python3 backend/desync/batch.py --platform sky130hd --set main <設計>`（途中から再開できる）→ `docs/paper/build.sh`

## 決まり

- Python は標準ライブラリだけで書く（依存を足すときは理由を書く）。例外は論文の図 `docs/paper/figures.py` の matplotlib（ツール本体は使わない）
- Yosys は flatten＋粗粒度セル（`$adff` など語単位）のまま扱う。techmap はバックエンド直前まで遅らせる
- 文献の主張を docs に書くときは `~/research/async-bundled-data-eda/sources/` のファイルと行を添える
- 指示ファイルは `AGENTS.md` のみ。`CLAUDE.md` は作らない
