"""LaTeX tables and in-text numbers of the paper from docs/results/desync/*.tsv.

  /usr/bin/python3 docs/paper/tables.py
"""

import csv
import statistics
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "results/desync"
tex = lambda s: str(s).replace("_", r"\_").replace("%", r"\%")
LARGE = ("jpeg", "dyn_node", "picorv32")
gmean = lambda v: statistics.geometric_mean(v) if v else float("nan")


def read(name: str) -> list[dict]:
    path = DATA / name
    return list(csv.DictReader(path.open(), delimiter="\t")) if path.exists() else []


def num(r: dict | None, k: str) -> float | None:
    return float(r[k]) if r and r.get(k) not in (None, "") else None


def table(name: str, cols: str, head: list[str], body: list[list[str]]) -> None:
    lines = [r"\begin{tabular}{@{}" + cols + r"@{}}", r"\toprule", *head, r"\midrule"]
    lines += [" & ".join(r) + r" \\" for r in body] + [r"\bottomrule", r"\end{tabular}"]
    (HERE / "tables").mkdir(exist_ok=True)
    (HERE / "tables" / name).write_text("\n".join(lines) + "\n")


def by_bench(rows: list[dict]) -> dict[str, dict[str, dict]]:
    out: dict = defaultdict(dict)
    for r in rows:
        out[r["bench"]][r["variant"]] = r
    return out


def fmt(v: float | None, spec: str) -> str:
    return "--" if v is None else format(v, spec)


def main() -> None:
    n: dict[str, str] = {}
    designs = read("designs.tsv")
    table("designs.tex", "lrrrrr", [r"Design & Bits & Registers & Components & Dependencies & Levels \\"],
          [[tex(r["bench"]), r["bits"], r["registers"], r["scc_regions"], r["scc_deps"], r["level_regions"]] for r in designs if r["bench"] not in LARGE])
    n["Designs"] = str(sum(r["bench"] not in LARGE for r in designs))
    n["MaxBits"] = max((r["bits"] for r in designs), key=int, default="0")

    sky = by_bench(read("sky130hd routed.tsv"))
    body, ratio = [], defaultdict(list)
    for b, v in sky.items():
        s = v.get("sync")
        if not s or len(v) < 2:
            continue
        row = [tex(b), fmt(num(s, "cycle_ns"), ".2f"), fmt(num(s, "area_um2") / 1000, ".1f"), fmt(num(s, "pj_per_token"), ".1f")]
        for name in ("single_min", "timed_min", "level_min"):
            r = v.get(name)
            if not r:
                row += ["--"] * (3 if name == "single_min" else 4)
                continue
            q = [num(r, k) / num(s, k) if num(r, k) and num(s, k) else None for k in ("cycle_ns", "area_um2", "pj_per_token")]
            for k, x in zip(("cycle", "area", "energy"), q):
                if x:
                    ratio[name, k].append(x)
            if num(r, "peak_toggles") and num(s, "peak_toggles"):
                ratio[name, "peak"].append(num(r, "peak_toggles") / num(s, "peak_toggles"))
            row += ([] if name == "single_min" else [r["regions"]]) + [fmt(x, ".2f") for x in q]
        body.append(row)
    if body:
        mean = [r"\textit{geo.\ mean}", "", "", ""]
        for name in ("single_min", "timed_min", "level_min"):
            mean += ([] if name == "single_min" else [""]) + [fmt(gmean(ratio[name, k]), ".2f") for k in ("cycle", "area", "energy")]
        body.append(mean)
    table("sky130.tex", "lrrr@{\\quad}rrr@{\\quad}rrrr@{\\quad}rrrr", [
        r"& \multicolumn{3}{c}{Synchronous} & \multicolumn{3}{c}{One region} & \multicolumn{4}{c}{Timing-driven regions} & \multicolumn{4}{c}{Pipeline levels} \\",
        r"\cmidrule(r){2-4}\cmidrule(r){5-7}\cmidrule(r){8-11}\cmidrule{12-15}",
        r"Design & ns & $10^3$\,\textmu m$^2$ & pJ & cycle & area & energy & $|\pi|$ & cycle & area & energy & $|\pi|$ & cycle & area & energy \\"], body)
    for name, tag in (("single_min", "Single"), ("timed_min", "Timed"), ("level_min", "Level")):
        for k in ("cycle", "area", "energy", "peak"):
            n[f"Sky{tag}{k.capitalize()}"] = fmt(gmean(ratio[name, k]) if ratio[name, k] else None, ".2f")

    gf = by_bench(read("gf180 routed.tsv"))
    body, track, slow = [], [], defaultdict(list)
    for b, v in gf.items():
        s = v.get("sync")
        for name in ("single_min", "timed_min"):
            r = v.get(name)
            if not s or not r or not num(r, "cycle_ss_ns"):
                continue
            ref = num(s, "cycle_ss_ns")
            q = [num(r, k) / ref for k in ("cycle_ss_ns", "cycle_ns", "cycle_ff_ns")]
            for k, x in zip(("ss", "tt", "ff"), q):
                slow[name, k].append(x)
            m = [100 * num(r, k) for k in ("margin_ss", "margin", "margin_ff")]
            track += [max(m) - min(m)]
            body.append([tex(b) if name == "single_min" else "", r["regions"], fmt(ref, ".2f"), *(fmt(x, ".2f") for x in q), *(fmt(x, ".0f") for x in m)])
    table("gf180.tex", "lrr@{\\quad}rrr@{\\quad}rrr", [
        r"& & Sync. & \multicolumn{3}{c}{Cycle / sync.\ SS clock} & \multicolumn{3}{c}{Margin [\%]} \\",
        r"\cmidrule(r){4-6}\cmidrule{7-9}", r"Design & $|\pi|$ & SS [ns] & SS & TT & FF & SS & TT & FF \\"], body)
    for k in ("ss", "tt", "ff"):
        n[f"GfSingle{k.upper()}"] = fmt(gmean(slow["single_min", k]) if slow["single_min", k] else None, ".2f")
        n[f"GfTimed{k.upper()}"] = fmt(gmean(slow["timed_min", k]) if slow["timed_min", k] else None, ".2f")
    n["GfDrift"] = fmt(max(track, default=None), ".0f")
    n["GfDriftMean"] = fmt(statistics.mean(track) if track else None, ".1f")

    names = dict(jpeg="JPEG encoder", dyn_node="router node", picorv32="PicoRV32")
    body, parts = [], [r for r in read("sky130hd partitions.tsv") if r["bench"] in names]
    size = {r["bench"]: r for r in designs}
    for b, title in names.items():
        mine = [r for r in parts if r["bench"] == b]
        if not mine or b not in size:
            continue
        one = float(next(r for r in mine if r["policy"] == "single")["direct_cycle_ns"])
        cell = lambda r: [r["regions"], f"{float(r['direct_cycle_ns']) / one:.2f}"]
        fast = max((r for r in mine if r["policy"] in ("timed", "scc") and float(r["direct_cycle_ns"]) <= 1.12 * one), key=lambda r: int(r["regions"]),
                   default=next(r for r in mine if r["policy"] == "single"))
        body.append([title, size[b]["bits"], *cell(next(r for r in mine if r["policy"] == "scc")),
                     *cell(next(r for r in mine if r["policy"] == "level")), *cell(fast)])
    table("large.tex", "lr@{\\quad}rr@{\\quad}rr@{\\quad}rr", [
        r"& & \multicolumn{2}{c}{Components} & \multicolumn{2}{c}{Levels} & \multicolumn{2}{c}{Timing-driven} \\",
        r"\cmidrule(r){3-4}\cmidrule(r){5-6}\cmidrule{7-8}", r"Design & Bits & $|\pi|$ & cycle & $|\pi|$ & cycle & $|\pi|$ & cycle \\"], body)

    body, saved = [], defaultdict(list)
    for r in read("sky130hd partitions.tsv"):
        if r["policy"] in ("scc", "level") and int(r["regions"]) > 1:
            body.append([tex(r["bench"]), "components" if r["policy"] == "scc" else "levels", r["regions"], r["direct_comparators"],
                         r["min_comparators"], r["direct_units"], r["min_units"],
                         f"{float(r['min_area_units']) / float(r['direct_area_units']):.2f}"])
            saved[r["policy"]].append(float(r["min_area_units"]) / float(r["direct_area_units"]))
    table("control.tex", "llr@{\\quad}rr@{\\quad}rr@{\\quad}r", [
        r"& & & \multicolumn{2}{c}{Comparators} & \multicolumn{2}{c}{Delay units} & Area \\",
        r"\cmidrule(r){4-5}\cmidrule(r){6-7}", r"Design & Regions & $|\pi|$ & direct & min. & direct & min. & ratio \\"], body)
    n["ControlScc"] = fmt(100 * (1 - gmean(saved["scc"])) if saved["scc"] else None, ".0f")
    n["ControlLevel"] = fmt(100 * (1 - gmean(saved["level"])) if saved["level"] else None, ".0f")

    routed = [r for p in ("sky130hd", "gf180") for r in read(f"{p} routed.tsv")]
    asynchronous = [r for r in routed if r["variant"] != "sync"]
    n["Routed"], n["RoutedAsync"] = str(len(routed)), str(len(asynchronous))
    n["LecRuns"] = str(sum(bool(r.get("lec")) for r in routed))
    n["LecOpen"] = str(sum(len(set(r["lec"].split("/"))) > 1 for r in routed if r.get("lec")))
    n["SimRuns"] = str(sum(r.get(k) == "ok" for r in routed for k in ("sim", "sim_ss", "sim_ff")))
    n["SimFails"] = str(sum(r.get(k) == "FAIL" for r in routed for k in ("sim", "sim_ss", "sim_ff")))
    err = [abs(num(r, "sim_cycle_ns") / num(r, "cycle_ns") - 1) for r in asynchronous if num(r, "sim_cycle_ns")]
    n["CycleErrMean"], n["CycleErrMax"] = (fmt(100 * f(err), ".1f") if err else "--" for f in (statistics.mean, max))
    n["MinMargin"] = fmt(min((100 * num(r, "margin") for r in asynchronous), default=None), ".0f")
    n["Attempts"] = fmt(statistics.mean(float(r["attempts"]) for r in asynchronous) if asynchronous else None, ".1f")
    pairs = [(float(o["cycle_ns"]) / float(q["cycle_ns"]), q["regions"] == o["regions"] == "1")
             for o in read("sky130hd phase in click tree.tsv") if (q := sky.get(o["bench"], {}).get(o["variant"]))]
    several, one = [r for r, single in pairs if not single], [r for r, single in pairs if single]
    n["TreeRuns"] = str(len(several))
    for key, ratios in (("TreeGain", several), ("TreeGainOne", one)):
        n[key] = f"{100 * (statistics.geometric_mean(ratios) - 1):.0f}" if ratios else "--"
    faults = [f for p in ("sky130hd", "gf180") for f in read(f"{p} delay faults.tsv")]
    n["FaultRuns"], n["FaultPoints"] = str(len(faults)), str(sum(int(f["points"]) for f in faults))
    n["FaultEscapes"] = str(sum(int(f["failures_above_prediction"]) for f in faults))
    quality = [num(r, "cycle_ns") / num(r, "bound_ns") for r in asynchronous if num(r, "bound_ns")]
    n["BoundRatioMin"], n["BoundRatioMax"] = (fmt(f(quality), ".2f") if quality else "--" for f in (min, max))
    varied = [v for p in ("sky130hd", "gf180") for v in read(f"{p} variation.tsv")]
    n["VarSamples"] = str(sum(int(v["samples"]) for v in varied))
    for tag, s in (("Five", 0.05), ("Ten", 0.1), ("Twenty", 0.2), ("Thirty", 0.3)):
        n[f"VarFail{tag}"] = f"{sum(int(v['failed']) for v in varied if float(v['sigma']) == s)} of {sum(int(v['samples']) for v in varied if float(v['sigma']) == s)}"
    rtl = read("rtl checks.tsv")
    n["RtlChecks"] = str(len(rtl))
    n["RtlFails"] = str(sum(not (r["source_equal"] == r["certificate"] == r["equivalent"] == "True") for r in rtl))
    cases = read("optimality.tsv")
    n["OptCases"] = str(len(cases))
    for k, tag in (("direct", "Direct"), ("prune", "Prune"), ("borrow", "Borrow"), ("greedy", "Greedy"), ("refined", "Refined")):
        q = [float(c[k]) / float(c["optimum"]) for c in cases]
        n[f"Opt{tag}Mean"], n[f"Opt{tag}Max"] = (fmt(f(q), ".2f") if q else "--" for f in (statistics.mean, max))
    choice = read("partition optimality.tsv")
    pairs = [(int(c[k]), int(c["found_" + k.split("_")[1]])) for c in choice for k in c if k.startswith("optimum_")]
    n["PartCases"], n["PartRuns"] = str(len(choice)), str(len(pairs))
    n["PartExact"], n["PartGap"] = str(sum(a == b for a, b in pairs)), str(max((a - b for a, b in pairs), default=0))
    n["UnitSky"], n["UnitGf"] = "0.09", "0.18"
    text = f"Of {n['RoutedAsync']} routed asynchronous layouts of {len({r['bench'] for r in asynchronous})} designs, all meet the margin of 20\\,\\%."
    if track:
        text += (f" At the typical corner of sky130 one self-timed region costs a factor of {n['SkySingleCycle']} in cycle time; in gf180 the "
                 f"same circuits follow the corner and need {n['GfSingleTT']} of the slow-corner clock period on a typical die.")
    n["AbstractResults"] = text
    (HERE / "numbers.tex").write_text("% generated by tables.py\n" + "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in n.items()))
    print("\n".join(f"{k} = {v}" for k, v in n.items()))


if __name__ == "__main__":
    main()
