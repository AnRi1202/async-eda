"""SDF-annotated simulation, throughput and power of routed netlists.

  /usr/bin/python3 backend/desync/gatesim.py build/desync/sky130hd/aes/level_min [--corner ss] [--power]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from async_eda.desync import Network                                                     # noqa: E402
from async_eda.flowcheck import add_specify_from_sdf, iverilog_name, run_iverilog, sanitize_for_iverilog   # noqa: E402
from async_eda.testbench import async_bench, data_ports, random_vectors, sync_bench, write_vectors          # noqa: E402
from designs import benches                                                       # noqa: E402
from flow import PLATFORMS, docker, inside                                               # noqa: E402

SKY = Path(os.environ.get("SKY130_MODELS", Path.home() / "tools/oss-cad-suite/examples/eqy/spm"))


RESET_PS = 100000            # the benches release rst_n here


def liberty_models(plat, out: Path) -> Path:
    """Functional Verilog from Liberty, each cell wrapped so that SDF paths can be attached."""
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = out.with_suffix(".raw.v")
    docker(["yosys", "-q", "-p", f"read_liberty -ignore_miss_func -ignore_miss_dir -ignore_miss_data_latch {plat.lib}; "
            f"proc; write_verilog -noattr {inside(raw)}"])
    text = []
    for name, ports, body in re.findall(r"^module (\S+?)\((.*?)\);\n(.*?)^endmodule", raw.read_text(), re.M | re.S):
        decl = "".join(f"  {d} {p};\n" for d, p in re.findall(r"^\s*(input|output) (\w+);", body, re.M))
        if not decl:
            text.append(f"module {name} (); endmodule\n")      # fillers and end caps
            continue
        names = [p.strip() for p in ports.split(",")]
        text.append(f"module {name}__f({ports});\n{body}endmodule\nmodule {name} ({ports});\n{decl}"
                    f"    {name}__f base ({', '.join(f'.{p}({p})' for p in names)});\nendmodule\n")
    out.write_text("`timescale 1ns/1ps\n" + "\n".join(text))
    return out


def _clamp(m: re.Match) -> str:
    return m[1] + "(" + ":".join(f"{max(0.0, float(m[i])):.3f}" for i in (2, 3, 4)) + ")"


def _unconditional(text: str) -> str:
    """Drop state-dependent refinements; the models carry one path per pin pair and check."""
    text = re.sub(r"\(COND [^()]*(\((?:pos|neg)edge \w+\))\)", r"\1", text)
    text = re.sub(r"^ *\(PERIOD .*\n", "", text, flags=re.M)
    out = []
    for cell in re.split(r"(?=^ \(CELL$)", text, flags=re.M):
        plain = set(re.findall(r"^ *\(IOPATH (\S+ \S+)", re.sub(r"\(COND [^\n]*\n *\(IOPATH.*", "", cell), re.M))
        def keep(m: re.Match) -> str:
            if m[2] in plain:
                return ""
            plain.add(m[2])
            return f"    {m[1]}\n"
        out.append(re.sub(r"^ *\(COND [^\n]*\n *(\(IOPATH (\S+ \S+) .*\))\)\n", keep, cell, flags=re.M))
    return "".join(out)


def scale_lines(text: str, factor: float) -> str:
    """Speed up the request delay lines (not the reset line) by ``factor`` in an SDF."""
    def cell(m: re.Match) -> str:
        return re.sub(r"(?<=[(:])\d+\.\d+", lambda v: f"{float(v[0]) * factor:.3f}", m[0])
    return re.sub(r"^ \(CELL\n.*\n  \(INSTANCE u_dly_(?!go).*\n(?:.*\n)*?^ \)\n", cell, text, flags=re.M)


def vary_cells(text: str, sigma: float, rng: random.Random) -> str:
    """Scale the delays of every cell by its own random factor (normal, at least 0.3); wires and checks stay."""
    def cell(m: re.Match) -> str:
        f = max(0.3, rng.gauss(1.0, sigma))
        return re.sub(r"\(IOPATH.*", lambda p: re.sub(r"(?<=[(:])\d+\.\d+", lambda v: f"{float(v[0]) * f:.3f}", p[0]), m[0])
    return re.sub(r"^ \(CELL\n(?:.*\n)*?^ \)\n", cell, text, flags=re.M)


def gate_sources(plat, sta: Path, sim: Path, change=None) -> tuple[list[Path], Path]:
    netlist, sdf = sanitize_for_iverilog(sta / "final.v", sta / "final.sdf", sim)
    # Icarus rejects a negative stand-alone limit; zero is the stricter (pessimistic) choice.
    sdf.write_text(re.sub(r"(\((?:SETUP|HOLD|RECOVERY|REMOVAL) .*)\((-?[\d.]+):(-?[\d.]+):(-?[\d.]+)\)", _clamp,
                          _unconditional(sdf.read_text())))
    if change:
        sdf.write_text(change(sdf.read_text()))
    if plat.name == "sky130hd":
        cells = add_specify_from_sdf(SKY / "sky130_fd_sc_hd.v", sdf, sim / "cells.v", checks=True)
        return [netlist, SKY / "primitives.v", cells], sdf
    models = liberty_models(plat, ROOT / "build/desync" / plat.name / "models.v")
    return [netlist, add_specify_from_sdf(models, sdf, sim / "cells.v", checks=True)], sdf


def simulate(result: dict, corner: str = "typ", *, power: bool = False, seeds=((0.0, 1), (4.0, 2), (15.0, 3)),
             vectors: int | None = None, period: float | None = None, change=None, label: str = "") -> dict:
    """``change`` rewrites the SDF text (fault and variation experiments); ``label`` names its work directory."""
    bench, plat = benches()[result["bench"]], PLATFORMS[result["platform"]]
    n = vectors or bench.vectors
    work = ROOT / "build/desync" / plat.name / result["bench"] / result["variant"]
    module = json.loads((work / "rtl" / f"{bench.top}_norm.json").read_text())["modules"][bench.top + "_sync"]
    ins, _ = data_ports(module)
    synchronous = result["variant"].startswith("sync")
    sta = ROOT / result["final"] / ({"typ": "sta_typ" if synchronous else "sta"}.get(corner, f"sta_{corner}"))
    sim = work / f"sim_{corner}{label}"
    sim.mkdir(exist_ok=True)
    vec = sim / "vec.hex"
    write_vectors(vec, ins, random_vectors(ins, n, 3, **bench.stimulus))
    (sim / "tb_ref.v").write_text(sync_bench(module, bench.top + "_sync", n))
    ref = run_iverilog([sim / "tb_ref.v", work / "rtl" / f"{bench.top}_sync.v"], sim, "ref", top="tb",
                       plusargs=[f"+vec={vec}"]).read_text()
    sources, sdf = gate_sources(plat, sta, sim, change)
    tool = Path.home() / "tools/oss-cad-suite/bin"
    out: dict = dict(corner=corner, tokens=n, distinct=len(set(ref.split())), runs=[])
    net = None if synchronous else Network.from_dict(json.loads(
        (ROOT / result["final"] / f"{bench.top}_async.network.json").read_text()))
    for jitter, seed in (seeds[:1] if synchronous else seeds):
        tag = f"gate{seed}"
        if synchronous:
            clock = period or result["min_period"][corner]
            text = sync_bench(module, bench.top + "_sync", n, period=clock, gate=True)
        else:
            text = async_bench(module, bench.top + "_async", n, jitter=jitter, seed=seed, gate=True,
                               has_in=net.ack_source is not None)
        (sim / f"tb_{tag}.v").write_text(text)
        plus = [f"+vec={vec}", f"+sdf={sdf}", "-sdf-verbose"]
        vcd = sim / f"{tag}.vcd"
        if power and seed == seeds[0][1]:
            plus.append(f"+vcd={vcd}")
        log = run_iverilog([sim / f"tb_{tag}.v", *sources], sim, tag, top="tb", defines=["FUNCTIONAL"],
                           flags=["-gspecify", "-ginterconnect"], plusargs=plus, tool_dir=tool,
                           transcript=sim / f"{tag}.txt").read_text()
        talk = (sim / f"{tag}.txt").read_text()
        wires, applied = sdf.read_text().count("(INTERCONNECT "), talk.count("Created a vpiInterModPath")
        if wires != applied or "SDF ERROR" in talk:
            raise RuntimeError(f"SDF annotation incomplete: {applied}/{wires} interconnects, "
                               f"{talk.count('SDF ERROR')} errors, see {sim / f'{tag}.txt'}")
        # Checks before the first token cover power-up and are not part of the contract.
        late = [v for v in re.findall(r"^Timing violation: (.*)", talk, re.M)
                if float(re.search(r" at ([\d.]+)", v)[1]) > 60]
        run = dict(jitter=jitter, match=log == ref, violations=len(late), example=late[:1], tokens=len(log.splitlines()),
                   cycle=float(re.search(r"cycle_ns ([\d.]+)", talk)[1]) if "cycle_ns" in talk else None)
        if power and seed == seeds[0][1]:
            run["power"] = measure_power(result, plat, sta, sim, vcd, n)
            vcd.unlink()
        out["runs"].append(run)
    return out


def measure_power(result: dict, plat, sta: Path, sim: Path, vcd: Path, n: int) -> dict:
    """Average power from the VCD on extracted wires, and switching concurrency."""
    raw = (sta / "final.v").read_text()
    prefix = "sky130_fd_sc_hd__" if plat.name == "sky130hd" else "gf180mcu_fd_sc_mcu9t5v0__"
    original = {iverilog_name(x): x for x in re.findall(rf"^\s*{prefix}\w+\s+\\(\S+)\s+\(", raw, re.M)}
    # The reset interval is cut out: its last values become the state at time 0.
    mapped, histogram, now, end, state = sim / "physical.vcd", {}, 0, 0, {}
    with vcd.open() as src, mapped.open("w") as dst:
        header = True
        for line in src:
            if header:
                m = re.match(r"\$scope module (\S+) \$end", line)
                if m:
                    line = f"$scope module {original.get(m[1], m[1])} $end\n"
                if line.startswith("$enddefinitions"):
                    header = False
                dst.write(line)
            elif line[0] == "#":
                now = int(line[1:]) - RESET_PS
                if now >= 0:
                    if state is not None:
                        dst.write("#0\n" + "".join(state.values()))
                        state = None
                    end = now
                    dst.write(f"#{now}\n")
            elif line[0] == "$":
                continue
            elif state is not None:
                state[line.split()[-1] if line[0] in "bBrR" else line[1:].strip()] = line
            else:
                if line[0] in "01":
                    histogram[now // 100] = histogram.get(now // 100, 0) + 1
                dst.write(line)
    env = dict(LIB=plat.lib if "typ" in sim.name else plat.corners[sim.name.split("_")[1]],
               ODB=inside(ROOT / result["results"] / "6_final.odb"), SDC=inside(ROOT / result["final"] / "place.sdc"),
               SPEF=inside(ROOT / result["results"] / "6_final.spef"), VCD=inside(mapped), OUT=inside(sim))
    docker(["openroad", "-no_init", "-no_splash", "-exit", "/work/backend/desync/power.tcl"], env, sim / "power.log")
    watts = json.loads((sim / "power.json").read_text())
    mapped.unlink()
    total = watts["Total"]["total"]
    steady = sorted(histogram.values())
    return dict(watts=total, leakage=watts["Total"]["leakage"], clock=watts.get("Clock", {}).get("total"),
                picojoule_per_token=total * end / n, window_ns=end / 1000,
                peak_toggles_100ps=steady[int(0.999 * (len(steady) - 1))], mean_toggles_100ps=sum(steady) / max(1, end // 100))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path)
    ap.add_argument("--corner", default="typ")
    ap.add_argument("--power", action="store_true")
    ap.add_argument("--period", type=float, help="clock period for a synchronous run")
    ap.add_argument("--vectors", type=int)
    a = ap.parse_args()
    result = json.loads((a.run / "result.json").read_text())
    out = simulate(result, a.corner, power=a.power, vectors=a.vectors, period=a.period)
    (a.run / f"sim_{a.corner}.json").write_text(json.dumps(out, indent=1))
    print(result["bench"], result["variant"], json.dumps(out))
    return 0 if all(r["match"] and not r["violations"] for r in out["runs"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
