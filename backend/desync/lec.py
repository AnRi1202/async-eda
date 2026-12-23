"""Prove that the routed netlist computes the original next-state and output functions.

  /usr/bin/python3 backend/desync/lec.py build/desync/sky130hd/gcd/level_min

The click controllers and delay lines are cut out and every click net is tied to one clock.  By the
flow-equivalence theorem the ordering of captures is the business of the certificate and of static
timing analysis; what remains is an ordinary register-to-register equivalence with the reference.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from async_eda.regions import run_yosys                       # noqa: E402
from designs import benches                                   # noqa: E402
from flow import PLATFORMS, docker, inside                    # noqa: E402


def liberty(plat) -> Path:
    out = ROOT / "build/desync" / plat.name / "cells.lib"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        docker(["bash", "-c", f"case {plat.lib} in *.gz) zcat {plat.lib};; *) cat {plat.lib};; esac > {inside(out)}"])
    return out


def tie_clicks(module: dict) -> int:
    """Replace each controller by the common clock; return the number of controllers removed."""
    cells = module["cells"]
    top = 1 + max(b for n in module["netnames"].values() for b in n["bits"] if isinstance(b, int))
    clicks = {}
    for name, c in cells.items():
        if re.fullmatch(r"u_ctl_\w+\.u_fire", name):
            out = [p for p, d in c["port_directions"].items() if d == "output"]
            clicks[name] = c["connections"][out[0]][0]
    for name in [n for n in cells if n.startswith(("u_ctl_", "u_dly_"))]:
        del cells[name]
    clk = [top]
    module["ports"] = {p: v for p, v in module["ports"].items() if not p.startswith("hs_")}
    module["ports"]["clk"] = dict(direction="input", bits=clk)
    module["netnames"]["clk"] = dict(hide_name=0, bits=clk, attributes={})
    dead = set(clicks.values())
    for c in cells.values():
        for pin, bits in c["connections"].items():
            c["connections"][pin] = [clk[0] if b in dead else b for b in bits]
    module["netnames"] = {n: v for n, v in module["netnames"].items() if not dead & set(v["bits"])}
    return len(clicks)


def reset_to_init(module: dict) -> None:
    """Turn asynchronously reset registers into plain ones that start from the reset value."""
    rst = module["ports"].pop("rst_n")["bits"]
    fresh = 0
    # Liberty registers with an active-low pin come out as an inverter and an active-high reset.
    low, high, grown = set(rst), set(), True
    while grown:
        grown = False
        for c in module["cells"].values():
            if c["type"] in ("$_NOT_", "$not", "$_BUF_") and len(c["connections"]["Y"]) == 1:
                a, y = c["connections"]["A"][0], c["connections"]["Y"][0]
                same = c["type"] == "$_BUF_"
                for source, target in ((low, low if same else high), (high, high if same else low)):
                    if a in source and y not in target:
                        target.add(y)
                        grown = True
    for name, c in module["cells"].items():
        fine = re.fullmatch(r"\$_DFF_P([PN])([01])_", c["type"])
        if fine:
            if c["connections"]["R"][0] not in (high if fine[1] == "P" else low):
                raise ValueError(f"{name}: reset is not rst_n")
            c["type"] = "$_DFF_P_"
            c["connections"].pop("R"), c["port_directions"].pop("R")
            fresh += 1
            module["netnames"][f"$aeda_init_{fresh}"] = dict(hide_name=1, bits=c["connections"]["Q"],
                                                             attributes=dict(init=fine[2]))
            continue
        if c["type"] not in ("$adff", "$adffe"):
            if c["type"].startswith(("$dff", "$_DFF", "$aldff", "$dlatch")):
                raise ValueError(f"{name}: register without the common reset")
            continue
        conn, par = c["connections"], c["parameters"]
        if conn["ARST"] != rst or int(par["ARST_POLARITY"], 2):
            raise ValueError(f"{name}: reset is not rst_n")
        c["type"] = "$dffe" if "EN" in conn else "$dff"
        value = par.pop("ARST_VALUE")[-len(conn["Q"]):]
        par.pop("ARST_POLARITY"), conn.pop("ARST"), c["port_directions"].pop("ARST")
        fresh += 1
        module["netnames"][f"$aeda_init_{fresh}"] = dict(hide_name=1, bits=conn["Q"], attributes=dict(init=value))


def miter(data: dict) -> dict:
    """Merge every matched pair onto the reference and flag the pairs that are still open."""
    module = data["modules"]["eq"]
    top = 1 + max(b for n in module["netnames"].values() for b in n["bits"] if isinstance(b, int))
    module["ports"] = {p: v for p, v in module["ports"].items() if v["direction"] == "input"}
    for k, (name, c) in enumerate([x for x in module["cells"].items() if x[1]["type"] == "$equiv"]):
        a, b, y = (c["connections"][p] for p in "ABY")
        module["cells"][name] = dict(type="$_BUF_", hide_name=1, parameters={}, attributes={},
                                     port_directions=dict(A="input", Y="output"), connections=dict(A=a, Y=y))
        if a != b:
            module["cells"][f"$open{k}"] = dict(
                type="$_XOR_", hide_name=1, parameters={}, attributes={}, connections=dict(A=a, B=b, Y=[top]),
                port_directions=dict(A="input", B="input", Y="output"))
            module["ports"][f"open{k}"] = dict(direction="output", bits=[top])
            top += 1
    return dict(modules=dict(eq=module))


def prove(run: Path) -> dict:
    result = json.loads((run / "result.json").read_text())
    plat, top = PLATFORMS[result["platform"]], result["top"]
    synchronous = result["variant"].startswith("sync")
    final = ROOT / result["final"] / ("sta_typ" if synchronous else "sta") / "final.v"
    work = (run / "lec").resolve()
    work.mkdir(exist_ok=True)
    begin = time.time()
    name = top + ("_sync" if synchronous else "_async")
    lib = liberty(plat)
    run_yosys(f'read_liberty -ignore_miss_func -ignore_miss_dir -ignore_miss_data_latch "{lib}"; read_verilog "{final}"; '
              f"hierarchy -top {name}; select -none; write_json raw.json", work)
    data = json.loads((work / "raw.json").read_text())
    removed = 0 if synchronous else tie_clicks(data["modules"][name])
    (work / "raw.json").write_text(json.dumps(data))
    # Only names of the source survive as matching points; generated names coincide by accident.
    private = r"rename -hide w:_*_"
    run_yosys(f"read_json raw.json; hierarchy -top {name}; flatten; proc; opt_clean; {private}; opt -full -nosdff; opt_clean; "
              f"rename {name} gate; write_json gate.json; design -reset; "
              f'read_verilog "{run.resolve() / "rtl" / (top + "_sync.v")}"; hierarchy -top {top}_sync; proc; flatten; '
              f"opt_clean; {private}; rename {top}_sync gold; write_json gold.json", work)
    for side in ("gate", "gold"):
        data = json.loads((work / f"{side}.json").read_text())
        reset_to_init(data["modules"][side])
        (work / f"{side}.json").write_text(json.dumps(data))
    log = run_yosys(
        "read_json gate.json; read_json gold.json; splitnets -ports -format []; techmap; opt -fast; dffunmap; simplemap; "
        "opt_clean; equiv_make gold gate eq; hierarchy -top eq; opt_clean; equiv_struct; equiv_simple; "
        "equiv_induct; equiv_status; write_json eq.json", work)
    (work / "lec.log").write_text(log)
    status = re.search(r"Found (\d+) \$equiv cells in eq:\s*Of those cells (\d+) are proven and (\d+) are unproven", log)
    total, good, bad = map(int, status.groups())
    reachability = 0
    if bad:
        # What is left may differ only in states that cannot be reached from reset.
        (work / "miter.json").write_text(json.dumps(miter(json.loads((work / "eq.json").read_text()))))
        run_yosys("read_json miter.json; hierarchy -top eq; techmap; opt -fast; dffunmap; aigmap; opt_clean; "
                  "write_aiger -zinit miter.aig", work)
        text = subprocess.run(["timeout", "300", "yosys-abc", "-c", "read miter.aig; strash; scorr; pdr"], cwd=work, text=True,
                              stdout=subprocess.PIPE).stdout
        (work / "pdr.log").write_text(text)
        if "Property proved" in text:
            reachability, bad = bad, 0
    return dict(bench=result["bench"], variant=result["variant"], platform=plat.name, controllers=removed, points=total,
                proven=good, by_reachability=reachability, unproven=bad, seconds=round(time.time() - begin, 1))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path)
    a = ap.parse_args()
    out = prove(a.run)
    (a.run / "lec.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out))
    return bool(out["unproven"])


if __name__ == "__main__":
    raise SystemExit(main())
