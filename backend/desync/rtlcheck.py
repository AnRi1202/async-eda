"""Fast pre-layout check of every benchmark: certificate plus flow equivalence at RTL.

  /usr/bin/python3 backend/desync/rtlcheck.py [bench ...] [--jobs 4] [--vectors 300]

Each design is converted under every partition policy, with the direct and the minimised network
sized for randomly drawn data delays, and simulated against four environment timings.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from async_eda.certify import certify                                                          # noqa: E402
from async_eda.desync import build_network, emit                                               # noqa: E402
from async_eda.flowcheck import run_iverilog                                                   # noqa: E402
from async_eda.granularity import merge_for_cycle                      # noqa: E402
from async_eda.minimize import Timing, cost, minimize, refine, size_direct                             # noqa: E402
from async_eda.regions import analyze, normalize, partition                                    # noqa: E402
from async_eda.testbench import async_bench, data_ports, agrees, random_vectors, source_bench, sync_bench, write_vectors   # noqa: E402
from designs import benches, fetch                                                             # noqa: E402

ENVIRONMENTS = ((0.0, 1), (0.5, 2), (5.0, 3), (30.0, 4))


def check(job: tuple[str, str, int]) -> list[dict]:
    name, policy, n = job
    bench, begin = benches()[name], time.time()
    work = ROOT / "build/desync/rtl" / f"{name}_{policy}"
    module = json.loads(normalize(bench.files, bench.top, work, **bench.options).read_text())["modules"][bench.top + "_sync"]
    design = analyze(module)
    ins, _ = data_ports(module)
    write_vectors(work / "vec.hex", ins, random_vectors(ins, n, 3, **bench.stimulus))
    (work / "tb_s.v").write_text(sync_bench(module, bench.top + "_sync", n))
    plus = [f"+vec={work / 'vec.hex'}"]
    ref = run_iverilog([work / "tb_s.v", work / f"{bench.top}_sync.v"], work, "sync", top="tb", plusargs=plus).read_text()
    opts = bench.options
    reset = opts.get("reset", "rst_n")
    (work / "tb_o.v").write_text(source_bench(module, bench.top, n, clock="clk", reset=reset,
                                              active=int(not opts.get("reset_low", reset == "rst_n")), params=opts.get("params")))
    orig = run_iverilog([work / "tb_o.v", *bench.files], work, "source", top="tb", plusargs=plus,
                        flags=[f"-I{i}" for i in opts.get("includes", ())]).read_text()
    same, known = agrees(orig, ref, sum(w for _, w in data_ports(module)[1]))
    groups, rng = partition(design, "scc" if policy == "timed" else policy), random.Random(7)
    if policy == "timed":
        need = {d: 1.2 * rng.uniform(0.5, 6) for d in build_network(design, groups, bench.top).deps}
        groups, _ = merge_for_cycle(design, groups, need, 0.6, 1.1 * max(need.values()))
    full = build_network(design, groups, bench.top)
    timing = Timing(unit=0.09, base=0.75, default_data=3.0, data={d: rng.uniform(0.5, 6) for d in full.deps})
    rows = []
    for mode, net in (("direct", size_direct(full, timing, 0.2)), ("min", refine(minimize(full, timing, 0.2), full, timing, 0.2))):
        rtl = emit(module, net, work / mode / f"{bench.top}_async.v")
        cert = certify(rtl, bench.top + "_async")
        sims = []
        for jitter, seed in ENVIRONMENTS:
            (rtl.parent / "tb.v").write_text(async_bench(module, bench.top + "_async", n, jitter=jitter, seed=seed,
                                                         has_in=net.ack_source is not None))
            log = run_iverilog([rtl.parent / "tb.v", rtl, *(ROOT / "cells" / c for c in ("click_node.v", "delay_line.v"))],
                               rtl.parent, f"async{seed}", top="tb", plusargs=plus).read_text()
            sims.append(log == ref and len(log.splitlines()) == n)
        rows.append(dict(bench=name, policy=policy, mode=mode, bits=sum(r.width for r in design.registers.values()),
                         regions=len(net.groups), deps=len(net.deps), source_equal=same, source_known=round(known, 3),
                         certificate=cert.ok, equivalent=all(sims),
                         distinct=len(set(ref.split())), unknown="x" in ref, **cost(net), seconds=round(time.time() - begin, 1)))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bench", nargs="*")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--vectors", type=int, default=300)
    a = ap.parse_args()
    fetch()
    jobs = [(b, p, a.vectors) for b in (a.bench or benches()) for p in ("scc", "level", "timed", "single")]
    rows = []
    with ProcessPoolExecutor(a.jobs) as pool:
        for part in pool.map(check, jobs):
            rows += part
            for r in part:
                print("  ".join(f"{k}={v}" for k, v in r.items()), flush=True)
    out = ROOT / "build/desync/rtl/summary.json"
    out.write_text(json.dumps(rows, indent=1))
    bad = [r for r in rows if not (r["source_equal"] and r["certificate"] and r["equivalent"]) or r["unknown"]]
    print(f"{len(rows) - len(bad)}/{len(rows)} passed")
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
