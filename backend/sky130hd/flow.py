"""sky130hd で 合成→配置配線（ORFS）→配線後 STA→SDF シミュ→同期版との比較 を通しで回す。

  /usr/bin/python3 backend/sky130hd/flow.py pipe3 [--variant 名前 --params "N12 4 N23 2"]

設定は backend/sky130hd/<example>_async/config.mk（ORFS）と下の DESIGNS。
生成物:
  build/orfs/...                         ORFS の results/logs/reports
  build/sky130hd/<example>/<variant>/    post_route/（STA・SDF・ネットリスト）, gatesim/
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from async_eda.flowcheck import (  # noqa: E402
    add_specify_from_sdf, compare, read_trace, run_iverilog, sanitize_for_iverilog)

HERE = Path(__file__).resolve().parent
# sky130_fd_sc_hd のセルモデル（specify なしの版。add_specify_from_sdf で補う）
MODELS = Path(os.environ.get("SKY130_MODELS",
                             Path.home() / "tools/oss-cad-suite/examples/eqy/spm"))

# example → (領域対と予算 "i:j:D_ij,...", 段数, 入力トークン数)。予算は <example>_async.sdc と同じ値
DESIGNS = {
    "fifo4": ("0:1:0.60,1:2:0.60,2:3:0.60", 4, 64),
    "pipe3": ("1:2:3.20,2:3:0.80", 3, 64),
}


def sh(cmd: list[str], **kw) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, **kw)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("example")
    ap.add_argument("--variant", default="base", help="ORFS の FLOW_VARIANT（params を変えるとき別名にする）")
    ap.add_argument("--params", help='VERILOG_TOP_PARAMS の上書き（例 "N12 4 N23 2"）')
    ap.add_argument("--skip-orfs", action="store_true", help="ORFS の結果が既にあれば使う")
    a = ap.parse_args(argv)

    pairs, depth, n = DESIGNS[a.example]
    design = f"{a.example}_async"
    results = f"/work/build/orfs/results/sky130hd/{design}/{a.variant}"
    out = ROOT / "build" / "sky130hd" / a.example / a.variant
    post = out / "post_route"

    # 1. ORFS（合成〜配線〜GDS）
    if not a.skip_orfs:
        make = [str(HERE / "run_orfs.sh"), design, f"FLOW_VARIANT={a.variant}"]
        if a.params:
            make.append(f"VERILOG_TOP_PARAMS={a.params}")
        sh(make + ["finish"])

    table, summary = post_route(results, post, pairs, "u_c")
    sta_ok = all(float(v) >= 0 for v in summary.values())
    gate, bad = simulate(a.example, post, out, n)

    print("\n== 配線後 STA の最悪スラック（max=setup・max_delay, min=hold・要求経路の min_delay）")
    print(", ".join(f"{k} {v} ns" for k, v in summary.items()), "→", "違反なし" if sta_ok else "違反あり")
    print("\n== 束データの余裕（配線後 STA, ns。margin は SDC の予算でなく実測どうしの比）")
    print(table, end="")
    print(f"\n== SDF シミュ: 出力トークン {len(gate.get('out', []))} 個（期待 {n + depth}）")
    print("同期版と一致" if not bad else "食い違い: " + ", ".join(map(str, bad)))
    return 0 if sta_ok and not bad and len(gate.get("out", [])) == n + depth else 1


def post_route(results, post, pairs, prefix, *, library=None, sdc=None):
    # 2. 配線後 STA（SPEF）→ 束データの余裕の表、SDF、ネットリスト
    env = dict(os.environ, ORFS_ENV=(f"-e RESULTS={results} "
                                     f"-e OUT=/work/{post.relative_to(ROOT)} -e PAIRS={pairs} -e CLICK_PREFIX={prefix}"))
    if sdc is not None:
        env["ORFS_ENV"] += f" -e CHECK_SDC=/work/{sdc.relative_to(ROOT)}"
    if library is not None:
        env["ORFS_CORNER_LIB"] = str(library.resolve())
    sh([str(HERE / "orfs.sh"), "openroad", "-no_init", "-exit",
        "backend/sky130hd/post_route_sta.tcl"], env=env, stdout=subprocess.DEVNULL)
    table = (post / "bundling.tsv").read_text()
    summary = dict(l.split("\t") for l in (post / "sta_summary.tsv").read_text().splitlines()[1:])
    return table, summary


def example_sources(example):
    directory = ROOT / "examples" / example
    return [directory / f"{example}.v", *sorted((directory / "rtl").glob("*.v"))]


def simulate(example, post, out, n, *, timing_seed=7, interconnect=False, min_outputs=None, synchronous_gate=False, period_ns=None, activity=False, arrival_ns=None):
    # 3. SDF つきゲートレベルシミュ（iverilog）
    sim = out / "gatesim"
    netlist, sdf = sanitize_for_iverilog(post / "final.v", post / "final.sdf", sim)
    cells = add_specify_from_sdf(MODELS / "sky130_fd_sc_hd.v", sdf, sim / "cells_specify.v")
    ex = ROOT / "examples" / example
    flags = ["-gspecify"]
    plusargs = [f"+sdf={sdf.resolve()}", f"+latency={(sim / f'latency_{timing_seed}.tsv').resolve()}"]
    if activity:
        plusargs.append(f"+activity={(sim / f'activity_{timing_seed}.vcd').resolve()}")
    tool_dir = transcript = None
    if interconnect:
        tool_dir = Path(os.environ.get("SKY130_IVERILOG_BIN", Path.home() / "tools/oss-cad-suite/bin"))
        flags.append("-ginterconnect")
        plusargs.append("-sdf-verbose")
        transcript = sim / f"sdf_annotation_{timing_seed}.log"
    params = {"N": n, "TSEED": timing_seed}
    if arrival_ns is not None:
        params["ARRIVAL_NS"] = arrival_ns
    if period_ns is not None:
        params["PERIOD_NS"] = period_ns
    log = run_iverilog(
        [ex / f"tb_{example}.v", netlist, MODELS / "primitives.v", cells], sim, "gate" if timing_seed == 7 else f"gate_{timing_seed}",
        defines=["SYNC_GATE" if synchronous_gate else "ASYNC", "GATE", "FUNCTIONAL"], params=params, top=f"tb_{example}",
        flags=flags, plusargs=plusargs, tool_dir=tool_dir, transcript=transcript)
    if interconnect:
        messages = transcript.read_text()
        expected = sdf.read_text().count("(INTERCONNECT ")
        applied = messages.count("Created a vpiInterModPath")
        problems = [line for line in messages.splitlines() if "SDF ERROR" in line or
                    ("SDF WARNING" in line and "TIMINGCHECK not supported" not in line)]
        if not expected or expected != applied or problems:
            raise RuntimeError(f"SDF annotation: {applied}/{expected} interconnects, see {transcript}")
        print(f"SDF annotation: {applied}/{expected} interconnects", flush=True)

    # 4. 同期版（RTL）と出力トークン列を比べる
    sync = read_trace(run_iverilog([ex / f"tb_{example}.v", *example_sources(example)], sim, "sync",
                                   params=params, top=f"tb_{example}"))
    gate = read_trace(log)
    bad = compare({"out": sync["out"]}, {"out": gate.get("out", [])}, min_len=n + 1 if min_outputs is None else min_outputs)

    return gate, bad


if __name__ == "__main__":
    raise SystemExit(main())
