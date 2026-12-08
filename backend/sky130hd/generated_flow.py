"""Route a generated pipeline and size its request delays from extracted STA."""

import argparse
import csv
import io
import math
from pathlib import Path
from tempfile import mkdtemp

from constraints import write_sdc
from gcd_restart import check_gcd_restart
from flow import HERE, ROOT, example_sources, post_route, sh, simulate
from async_eda.flowcheck import read_trace
from async_eda.netlist import load_json, synth_to_json
from async_eda.pipeline import generate_pipeline, pipeline_regions


def in_container(path):
    return f"/work/{path.relative_to(ROOT)}"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("example", choices=("fifo4", "pipe3", "pipe4", "gcd4", "gcd_transaction", "epfl_int2float"))
    ap.add_argument("--margin", type=float, default=0.20)
    ap.add_argument("--max-routes", type=int, default=6)
    ap.add_argument("--corner-libs", type=Path, help="close the autonomous GCD bundling margin across these NLDM libraries")
    args = ap.parse_args()
    if args.corner_libs and args.example != "gcd_transaction":
        ap.error("--corner-libs currently requires gcd_transaction")
    if not math.isfinite(args.margin) or args.margin < 0 or args.max_routes < 2:
        ap.error("expected a nonnegative finite margin and at least two routes")
    name = args.example
    design = f"{name}_async"
    base = ROOT / "build/sky130hd" / name
    base.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix="generated_", dir=base))
    print(work, flush=True)
    autonomous = name == "gcd_transaction"
    feedback = name == "gcd4" or autonomous
    source = synth_to_json(example_sources(name), name, work / "sync.json", check=True,
                           unmap_enable=feedback)
    depth = 2 if feedback else len(pipeline_regions(load_json(source, name)))
    edges = [(i, i + 1, "A") for i in range(depth - 1)]
    if feedback:
        edges.append((1, 0, "A" if autonomous else "B"))
    delays = [1] * len(edges)
    budgets = [10.0] * len(edges)  # First route measures data paths; these are provisional.
    history = work / "iterations.tsv"
    history.write_text("route\tdelays\tbudgets_ns\tmax_slack_ns\tmin_slack_ns\tmin_margin_pct\n")
    for attempt in range(1, args.max_routes + 1):
        variant = f"{work.name}_{attempt}"
        out = work / str(attempt)
        out.mkdir()
        rtl = out / f"{design}.v"
        sdc = out / f"{design}.sdc"
        generate_pipeline(source, name, rtl, delays, feedback=feedback,
                          enable_port="step_enable" if autonomous else None)
        write_sdc(sdc, depth, edges, budgets, args.margin, autonomous=autonomous)
        sh([str(HERE / "run_orfs.sh"), "generated", f"DESIGN_NAME={design}",
            f"DESIGN_NICKNAME={design}", f"FLOW_VARIANT={variant}", "NUM_CORES=4",
            f"VERILOG_FILES=/work/cells/sky130hd/click_ctrl.v /work/cells/sky130hd/delay_line.v /work/cells/sky130hd/loop_click.v {in_container(rtl)}",
            f"SDC_FILE={in_container(sdc)}", "VERILOG_TOP_PARAMS=", "finish"])
        pairs = ",".join(f"{i}:{j}:{v}:{pin}" for (i, j, pin), v in zip(edges, budgets))
        if autonomous:
            pairs += ":B"  # Additional endpoint on the final (return) edge.
        results = f"/work/build/orfs/results/sky130hd/{design}/{variant}"
        post = out / "post_route"
        table, summary = post_route(results, post, pairs, "u_click_")
        rows = list(csv.DictReader(io.StringIO(table), delimiter="\t"))
        if [r["pair"] for r in rows] != [f"{i}->{j}" for i, j, _ in edges]:
            raise ValueError("incomplete STA path report")
        guard_max = 0.0
        if autonomous:
            with (post / "enable_timing.tsv").open() as report:
                guard_max = float(next(csv.DictReader(report, delimiter="\t"))["enable_max_ns"])
        margins = [float(r["margin"].rstrip("%")) for r in rows]
        with history.open("a") as f:
            print(attempt, delays, budgets, summary["max"], summary["min"], min(margins),
                  sep="\t", file=f)
        print(history.read_text(), flush=True)
        if (attempt > 1 and all(float(v) >= 0 for v in summary.values())
                and min(margins) >= 100 * args.margin):
            if args.corner_libs:
                from gcd_corners import audit
                corners = audit(out, args.corner_libs, args.margin)
                additions = [0] * len(edges)
                for measured, guard, status in corners:
                    for k, pct in enumerate(measured):
                        # Re-route and remeasure after a conservative incremental change.
                        if pct < 100 * args.margin:
                            additions[k] = max(additions[k], 1)
                    if guard <= 0:
                        additions[-1] = max(additions[-1], 1)
                    if status != "256/256" and min(measured) >= 100 * args.margin and guard > 0:
                        raise RuntimeError(f"functional failure with positive path margins: {status}")
                if any(additions):
                    delays = [n + inc for n, inc in zip(delays, additions)]
                    continue
            n = 2048 if name == "epfl_int2float" else (256 if feedback else 64)
            for seed in (7, 11, 23):
                gate, bad = simulate(name, post, out, n, timing_seed=seed, interconnect=True, min_outputs=n if autonomous else n + 1)
                values = gate.get("out", [])
                expected = len(read_trace(out / "gatesim/sync.log")["out"]) if feedback else n + depth
                if bad or len(values) != expected or any(set(v.lower()) & {"x", "z"} for v in values):
                    raise RuntimeError(f"SDF comparison failed for seed {seed}: {len(values)} tokens, {bad}")
                print(f"SDF seed {seed}: {len(values)} matching tokens; results: {out}")
            if autonomous:
                check_gcd_restart(out)
                print("SDF: recovered after mid-computation and pending-output resets")
            return 0
        previous = (budgets[:], delays[:])
        for i, r in enumerate(rows):
            data = float(r["data_max"])
            cap = float(r["cap_minus_setup"])
            req = min(float(r["req_min_rise"]), float(r["req_min_fall"]))
            # Allow 0.1 ns for route changes; keep established budgets on later passes.
            needed = data - cap
            if autonomous and i == len(edges) - 1:
                needed = max(needed, guard_max)
            measured = math.ceil((needed + 0.10) * 20) / 20
            budgets[i] = measured if attempt == 1 else max(measured, budgets[i])
            target = max(budgets[i] * (1 + args.margin), data * (1 + args.margin) - cap)
            if req < target + 0.02:
                # sky130hd clkdlybuf4s25 estimate; every change is routed and measured.
                delays[i] += math.ceil((target + 0.02 - req) / 0.23)
        if previous == (budgets, delays):
            raise RuntimeError(f"remaining STA violation cannot be fixed by request delay sizing: {post}")
    raise RuntimeError(f"timing did not close after {args.max_routes} routes: {history}")


if __name__ == "__main__":
    raise SystemExit(main())
