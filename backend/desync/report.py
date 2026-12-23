"""Collect finished runs into docs/results/desync/*.tsv and the tables of the paper.

  /usr/bin/python3 backend/desync/report.py
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from async_eda.desync import build_network                         # noqa: E402
from async_eda.regions import analyze, partition                   # noqa: E402
from designs import benches                                        # noqa: E402

RUNS, OUT, PAPER = ROOT / "build/desync", ROOT / "docs/results/desync", ROOT / "docs/paper"
ORDER = ("pipe4", "spi", "gcd", "uart", "fpadd", "jpeg_qnr", "fir8", "cordic", "tpu4", "riscv32i", "aes", "picorv32", "dyn_node", "jpeg")
VARIANTS = ("sync", "single_min", "timed_min", "level_min", "scc_min")
NAMES = dict(sync="sync", single_min="single", timed_min="timed", level_min="level", scc_min="SCC")


def load(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def write(name: str, rows: list[dict]) -> None:
    if not rows:
        return
    with (OUT / name).open("w", newline="") as f:
        w = csv.DictWriter(f, list(dict.fromkeys(k for r in rows for k in r)), delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows({k: f"{v:.4g}" if isinstance(v, float) else v for k, v in r.items()} for r in rows)
    print(f"{name}: {len(rows)} rows")


def run_row(d: Path) -> dict | None:
    r = load(d / "result.json")
    if not r:
        return None
    if "summary" not in r:
        return None                      # measured after synthesis only
    s, row = r["summary"], dict(bench=r["bench"], variant=r["variant"], platform=r["platform"], target_ns=r["period"])
    row.update(regions=r.get("regions", ""), area_um2=s["area_um2"], control_um2=s.get("control_um2", 0.0),
               delay_um2=s.get("delay_um2", 0.0))
    if r["variant"] == "sync":
        row.update(cycle_ns=r["min_period"]["typ"], **{f"cycle_{c}_ns": v for c, v in r["min_period"].items() if c != "typ"})
    else:
        g = r["signoff"]
        row.update(comparators=r["cost"]["comparators"], delay_units=r["cost"]["buffers"], attempts=r["history"][-1]["attempt"],
                   cycle_ns=g["cycle"], bound_ns=r.get("bound", ""), margin=g["margin"], hold_ns=g["hold"], hazard_ns=g["hazard"],
                   reset_ns=g["reset"])
        for c, v in r["corners"].items():
            row.update({f"cycle_{c}_ns": v["cycle"], f"margin_{c}": v["margin"], f"hold_{c}_ns": v["hold"], f"hazard_{c}_ns": v["hazard"]})
    for sim in sorted(d.glob("sim_*.json")):
        corner, data = sim.stem[4:], load(sim)
        first, tag = data["runs"][0], "" if corner == "typ" else f"_{corner}"
        row[f"sim{tag}"] = "ok" if all(x["match"] and not x["violations"] for x in data["runs"]) else "FAIL"
        row[f"sim_cycle{tag}_ns"] = first["cycle"]
        if first.get("power"):
            row[f"pj_per_token{tag}"] = first["power"]["picojoule_per_token"]
            row[f"peak_toggles{tag}"] = first["power"]["peak_toggles_100ps"]
    lec = load(d / "lec.json")
    if lec:
        row.update(lec=f"{lec['points'] - lec['unproven']}/{lec['points']}",
                   lec_method=lec["method"] + ("+pdr" if lec["by_reachability"] else ""))
    row["seconds"] = r["seconds"]
    return row


def designs() -> list[dict]:
    rows = []
    for b in ORDER:
        top = benches()[b].top
        found = sorted(RUNS.glob(f"*/{b}/*/rtl/{top}_norm.json")) + sorted(RUNS.glob(f"rtl/{b}_*/{top}_norm.json"))
        if not found:
            continue
        d = analyze(json.loads(found[0].read_text())["modules"][top + "_sync"])
        row = dict(bench=b, registers=len(d.registers), bits=sum(r.width for r in d.registers.values()))
        for p in ("scc", "level"):
            net = build_network(d, partition(d, p), top)
            row.update({f"{p}_regions": len(net.groups), f"{p}_deps": len(net.deps), f"{p}_comparators": len(net.terms)})
        rows.append(row)
    return rows


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    write("designs.tsv", designs())
    for plat in ("sky130hd", "gf180"):
        rows = [run_row(d) for b in ORDER for d in sorted((RUNS / plat / b).glob("*")) if d.is_dir()]
        rows = [r for r in rows if r]
        rank = {v: k for k, v in enumerate(VARIANTS)}
        rows.sort(key=lambda r: (ORDER.index(r["bench"]), rank.get(r["variant"], 9), r["variant"]))
        write(f"{plat} routed.tsv", [r for r in rows if not r["variant"].endswith(("_cts", "_synth"))])
        write(f"{plat} placed sweeps.tsv", [r for r in rows if r["variant"].endswith("_cts")])
        write(f"{plat} partitions.tsv", [dict(bench=b, policy=r["policy"], regions=r["regions"], largest_bits=r["largest_bits"],
              bound_ns=r["bound"], direct_cycle_ns=r["direct_cycle"], min_cycle_ns=r["min_cycle"] or "",
              direct_comparators=r["direct"]["comparators"], min_comparators=(r["min"] or {}).get("comparators", ""),
              direct_units=r["direct"]["buffers"], min_units=(r["min"] or {}).get("buffers", ""), direct_area_units=r["direct_area"],
              min_area_units=r["min_area"] or "", seconds=r["seconds"])
              for b in ORDER for r in (load(RUNS / plat / b / "timed_min/explore.json")
                        or load(RUNS / plat / b / "timed_min_synth/explore.json")).get("rows", [])])
        write(f"{plat} delay faults.tsv", [dict(bench=f["bench"], variant=f["variant"], margin=f["margin"],
              predicted_factor=f["predicted_factor"], first_failure=f["first_failure"], passes_below_prediction=sum(
                  s == "ok" and float(k) < f["predicted_factor"] for k, s in f["outcomes"].items()),
              failures_above_prediction=len(f["false_pass"]), points=len(f["outcomes"]))
              for f in (load(p) for b in ORDER for p in sorted((RUNS / plat / b).glob("*/faults.json")))])
        write(f"{plat} variation.tsv", [dict(platform=plat, bench=v["bench"], variant=v["variant"], margin=v["margin"], **{
              k: x[k] for k in ("sigma", "samples", "failed", "cycle_mean")})
              for v in (load(p) for b in ORDER for p in sorted((RUNS / plat / b).glob("*/variation.json"))) for x in v["rows"]])
    checks = load(RUNS / "rtl/summary.json")
    write("rtl checks.tsv", checks or [])
    cases = [c for c in (load(RUNS / "optimality.json") or []) if c["status"] == "sat"]
    write("optimality.tsv", cases)
    write("partition optimality.tsv", load(RUNS / "partition_optimality.json") or [])
    if cases:
        for k in ("direct", "greedy", "refined"):
            q = [c[k] / c["optimum"] for c in cases]
            print(f"{k}/optimum: mean {statistics.mean(q):.3f} max {max(q):.3f} exact {sum(x < 1.005 for x in q)}/{len(q)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
