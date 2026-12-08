"""Compare routed GCD transaction engines at one sky130hd corner."""

import argparse
import csv
import json
import math
import os
import re
from pathlib import Path
from statistics import mean, median
from tempfile import mkdtemp

from flow import HERE, ROOT, post_route, sh, simulate
from async_eda.flowcheck import iverilog_name


def activity_power(out, post, design, variant, seed):
    """Restore physical instance names and require measured activity at every pin."""
    sim = out / "gatesim"
    raw = (post / "final.v").read_text()
    names = re.findall(r"^\s*sky130_fd_sc_hd__\w+\s+\\(\S+)\s+\(", raw, re.M)
    original = {iverilog_name(n): n for n in names}
    if len(original) != len(names):
        raise ValueError("ambiguous physical instance names in VCD")
    vcd = (sim / f"activity_{seed}.vcd").read_text()
    if not re.search(r"\$timescale\s+1ps\s+\$end", vcd):
        raise ValueError("expected picosecond VCD timestamps")
    last = re.findall(r"^#(\d+)$", vcd, re.M)[-1]
    mapped = re.sub(r"(?m)^(\$scope module )(\S+)( \$end)$",
                    lambda m: m[1] + original.get(m[2], m[2]) + m[3], vcd)
    power = out / f"power_{seed}"
    power.mkdir(exist_ok=True)
    activity = power / "physical.vcd"
    activity.write_text(mapped)
    options = (f"-e RESULTS=/work/build/orfs/results/sky130hd/{design}/{variant} "
               f"-e ACTIVITY=/work/{activity.relative_to(ROOT)} -e OUT=/work/{power.relative_to(ROOT)}")
    sh([str(HERE / "orfs.sh"), "openroad", "-no_init", "-exit", "backend/sky130hd/gcd_power.tcl"],
       env=dict(os.environ, ORFS_ENV=options))
    coverage = (power / "activity_coverage.txt").read_text()
    if not re.search(r"^unannotated\s+0$", coverage, re.M):
        raise ValueError(f"incomplete VCD annotation: {coverage}")
    pins = int(re.search(r"^vcd\s+(\d+)$", coverage, re.M)[1])
    watts = json.loads((power / "power.json").read_text())["Total"]["total"]
    # W * picoseconds = picojoules, including leakage and idle intervals.
    if design == "gcd_transaction_async":
        clocks = ("click_0", "click_1")
    elif design == "gcd_transaction_sync_icg":
        clocks = ("GCLK",)
    else:
        clocks = ("clk",)
    rises = []
    for clk in clocks:
        symbol = re.search(r"^\$var wire 1 (\S+) " + clk + r" \$end$", vcd, re.M)[1]
        rises.append(len(re.findall(r"^1" + re.escape(symbol) + "$", vcd, re.M)))
    duration_ps = int(last)
    return pins, watts * 1e6, watts * duration_ps / 256, 256e6 / duration_ps, "/".join(map(str, rises))


def measure(out, post, design, variant, synchronous, period, arrival_ns):
    with (post / "sta_summary.tsv").open() as f:
        slack = {r["side"]: float(r["worst_slack_ns"]) for r in csv.DictReader(f, delimiter="\t")}
    if min(slack.values()) < 0:
        raise ValueError(f"{design} has negative slack: {slack}")
    metrics = ROOT / "build/orfs/logs/sky130hd" / design / variant / "6_report.json"
    area = json.loads(metrics.read_text())["finish__design__instance__area__stdcell"]
    results = []
    for seed in (7, 11, 23):
        trace, bad = simulate("gcd_transaction", post, out, 256, interconnect=True, min_outputs=256,
                              timing_seed=seed, synchronous_gate=synchronous, period_ns=period, activity=True,
                              arrival_ns=arrival_ns)
        if bad or len(trace.get("out", [])) != 256:
            raise RuntimeError(f"{design}: SDF comparison failed for seed {seed}: {bad}")
        latency = out / "gatesim" / f"latency_{seed}.tsv"
        samples = [float(line.split()[1]) for line in latency.read_text().splitlines()]
        if len(samples) != 256 or min(samples) <= 0:
            raise ValueError(f"incomplete timing trace: {latency}")
        results.append([design, seed, arrival_ns, area, slack["max"], slack["min"],
                        mean(samples), median(samples), max(samples),
                        *activity_power(out, post, design, variant, seed)])
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("async_iteration", type=Path, help="closed iteration from generated_flow.py gcd_transaction")
    ap.add_argument("--period", type=float, default=2.5, help="synchronous period in ns")
    ap.add_argument("--reference-run", type=Path,
                    help="remeasure the two existing routed synchronous designs in this comparison directory")
    a = ap.parse_args()
    if not math.isfinite(a.period) or a.period <= 0:
        ap.error("period must be finite and positive")
    async_out = a.async_iteration.resolve()
    async_variant = f"{async_out.parent.name}_{async_out.name}"
    out = Path(mkdtemp(prefix="compare_", dir=async_out.parent))
    sdc = out / "clock.sdc"
    sdc.write_text((HERE / "gcd_transaction_sync/clock.sdc").read_text().replace(
        "-period 2.5 ", f"-period {a.period} "))
    refs = []
    for gated in (False, True):
        design = "gcd_transaction_sync_icg" if gated else "gcd_transaction_sync"
        if a.reference_run:
            prior = a.reference_run.resolve()
            if (prior / "clock.sdc").read_bytes() != sdc.read_bytes():
                ap.error("saved reference SDC differs from the requested clock and input constraints")
            variant = prior.name
        else:
            variant = out.name
            sh([str(HERE / "run_orfs.sh"), "gcd_transaction_sync", f"DESIGN_NICKNAME={design}",
                f"FLOW_VARIANT={variant}", "NUM_CORES=4", f"VERILOG_TOP_PARAMS=GATE_CLOCK {int(gated)}",
                f"SDC_FILE=/work/{sdc.relative_to(ROOT)}", "finish"])
        post = out / design / "post_route"
        post_route(f"/work/build/orfs/results/sky130hd/{design}/{variant}", post, "", "")
        refs.append((post, design, variant, True))
    refs.append((async_out / "post_route", "gcd_transaction_async", async_variant, False))
    rows = []
    for arrival_ns in (0, 250):
        for post, label, routed, is_sync in refs:
            sim_out = out / label / f"arrival_{arrival_ns}"
            rows.extend(measure(sim_out, post, label, routed, is_sync, a.period, arrival_ns))
    dest = out / "GCD transaction area latency and energy.tsv"
    with dest.open("w") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(["design", "seed", "arrival_interval_ns", "stdcell_um2", "setup_slack_ns", "hold_slack_ns",
                         "mean_accept_to_result_ns", "median_ns", "max_ns", "annotated_pins", "average_uW", "pJ_per_result",
                         "observed_Mresults_per_s", "datapath_clock_rises"])
        writer.writerows(rows)
    print(dest.read_text(), dest)


if __name__ == "__main__":
    main()
