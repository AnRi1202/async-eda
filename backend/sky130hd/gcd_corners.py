"""Recheck one autonomous GCD layout with each available sky130hd NLDM library."""

import argparse
import ast
import csv
import hashlib
from pathlib import Path
import subprocess
from tempfile import mkdtemp

from gcd_restart import check_gcd_restart
from flow import post_route, simulate
from constraints import write_sdc


def checked_budgets(out, db, lib, paths, guard_max, margin):
    # Choose a budget strictly between required data arrival and latest budget
    # allowed by the measured request. Both bounds use the same routed corner.
    budgets = []
    usable = []
    for i, row in enumerate(paths):
        data = float(row["data_max"])
        cap = float(row["cap_minus_setup"])
        lower = max(data - cap, guard_max if i == 1 else 0.0)
        req = min(float(row["req_min_rise"]), float(row["req_min_fall"]))
        usable.append(min(float(row["margin"].rstrip("%")), 100 * (req / lower - 1)))
        budgets.append(round((lower + req / (1 + margin)) / 2, 4))
    if min(usable) < 100 * margin:
        return usable, {"max": "", "min": ""}
    sdc = out / "corner.sdc"
    write_sdc(sdc, 2, [(0, 1, "A"), (1, 0, "A")], budgets, margin, autonomous=True)
    pairs = f"0:1:{budgets[0]}:A,1:0:{budgets[1]}:A:B"
    _, slack = post_route(db, out / "checked", pairs, "u_click_", library=lib, sdc=sdc)
    return usable, slack


def audit(route, lib_dir, margin=0.20):
    with (route.parent / "iterations.tsv").open() as f:
        row = next(r for r in csv.DictReader(f, delimiter="\t") if r["route"] == route.name)
    forward, backward = ast.literal_eval(row["budgets_ns"])
    pairs = f"0:1:{forward}:A,1:0:{backward}:A:B"
    variant = f"{route.parent.name}_{route.name}"
    db = f"/work/build/orfs/results/sky130hd/gcd_transaction_async/{variant}"
    work = Path(mkdtemp(prefix="corners_", dir=route))
    summary = work / "GCD timing and functional results by PVT corner.tsv"
    libs = sorted(p for p in lib_dir.glob("sky130_fd_sc_hd__*.lib") if "ccsnoise" not in p.name)
    if not libs:
        raise ValueError(f"no sky130hd NLDM libraries in {lib_dir}")
    results = []
    with summary.open("w") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(["corner", "max_slack_fixed_budget_ns", "min_slack_fixed_budget_ns",
                         "forward_margin_pct", "return_margin_pct", "enable_settle_slack_ns",
                         "max_slack_corner_sdc_ns", "min_slack_corner_sdc_ns", "sdf_results", "liberty_sha256"])
        for lib in libs:
            corner = lib.stem.split("__")[1]
            out = work / corner
            post = out / "post_route"
            _, slack = post_route(db, post, pairs, "u_click_", library=lib)
            with (post / "bundling.tsv").open() as table:
                paths = list(csv.DictReader(table, delimiter="\t"))
                margins = [float(r["margin"].rstrip("%")) for r in paths]
            with (post / "enable_timing.tsv").open() as table:
                guard_row = next(csv.DictReader(table, delimiter="\t"))
                guard = float(guard_row["slack_ns"])
            usable, checked = checked_budgets(out, db, lib, paths, float(guard_row["enable_max_ns"]), margin)
            try:
                gate, bad = simulate("gcd_transaction", post, out, 256, interconnect=True, min_outputs=256)
                status = "256/256" if not bad and len(gate["out"]) == 256 else "mismatch"
            except subprocess.CalledProcessError:
                transcript = out / "gatesim/sdf_annotation_7.log"
                if not transcript.exists():
                    raise
                message = next((l for l in transcript.read_text().splitlines() if l.startswith("FATAL:")), None)
                if message is None:
                    raise
                status = message.split(".v:", 1)[-1]
            if checked["max"] != "" and min(map(float, checked.values())) < 0:
                raise RuntimeError(f"check setup/hold and corner constraints: {out / 'checked'}")
            if status == "256/256":
                check_gcd_restart(out)
            results.append((usable, guard, status))
            writer.writerow([corner, slack["max"], slack["min"], *margins, round(guard, 6), checked["max"], checked["min"], status,
                             hashlib.sha256(lib.read_bytes()).hexdigest()])
            f.flush()
            print(corner, margins, status, flush=True)
    print(summary)
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("iteration", type=Path)
    ap.add_argument("--lib-dir", type=Path,
                    default=Path.home() / ".ciel/sky130A/libs.ref/sky130_fd_sc_hd/lib")
    args = ap.parse_args()
    route = args.iteration.resolve()
    results = audit(route, args.lib_dir)
    return int(any(min(margins) < 20 or guard <= 0 or status != "256/256"
                   for margins, guard, status in results))


if __name__ == "__main__":
    raise SystemExit(main())
