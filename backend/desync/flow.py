"""Synthesise, minimise, route and sign off a desynchronised design with ORFS.

  /usr/bin/python3 backend/desync/flow.py aes --platform sky130hd --policy scc --mode min
  /usr/bin/python3 backend/desync/flow.py aes --sync

Results go to build/desync/<platform>/<bench>/<variant>/ and are summarised in result.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from async_eda.certify import certify                                     # noqa: E402
from async_eda.desync import JOIN, SINK, Network, build_network, emit     # noqa: E402
from async_eda.granularity import budgets, coarsen, cycle_bound, merge_for_cycle # noqa: E402
from async_eda.marked_graph import Edge, cycle_time, longest              # noqa: E402
from async_eda.minimize import Timing, cost, minimize, objective, refine, separation, size_direct   # noqa: E402
from async_eda.regions import IN, OUT, analyze, normalize, partition      # noqa: E402
from designs import IMAGE, benches, fetch                                 # noqa: E402

FLOW = "/OpenROAD-flow-scripts/flow"


@dataclass
class Platform:
    name: str
    cells: str
    lib: str
    corners: dict[str, str]
    out: str                 # output pin of and2 / delay cell
    fire: tuple[str, str]
    cmp_phase: str           # comparator pin tied to the node's own phase
    unit: float
    base: float
    handshake: float             # budget of a phase from its register to a port
    flags: tuple[str, ...] = ()


_GF = f"{FLOW}/platforms/gf180/lib/gf180mcu_fd_sc_mcu9t5v0__"
PLAIN_UNIT = dict(sky130hd=0.25, gf180=0.6)           # coarse single-cell lines (--plain-delay)
PLATFORMS = {
    "sky130hd": Platform("sky130hd", "sky130hd", f"{FLOW}/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib",
                         {}, "X", ("A", "B"), "B", 0.09, 0.75, 0.65),
    "gf180": Platform("gf180", "gf180", _GF + "tt_025C_5v00.lib.gz",
                      dict(ss=_GF + "ss_125C_4v50.lib.gz", ff=_GF + "ff_n40C_5v50.lib.gz"),
                      "Z", ("A1", "A2"), "A2", 0.175, 0.9, 1.1, ("CORNER=TC", "PWR_NETS_VOLTAGES=", "GND_NETS_VOLTAGES=")),
}


def docker(cmd: list[str], env: dict[str, str] | None = None, log: Path | None = None) -> None:
    args = ["docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}", "-v", f"{ROOT}:/work", "-w", "/work",
            "-e", "HOME=/tmp"]
    for k, v in (env or {}).items():
        args += ["-e", f"{k}={v}"]
    args += [IMAGE, "bash", "-c", 'source /OpenROAD-flow-scripts/env.sh >/dev/null; "$@"', "_", *cmd]
    r = subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if log:
        log.write_text(r.stdout)
    if r.returncode:
        raise RuntimeError("container step failed:\n" + "\n".join(r.stdout.strip().splitlines()[-15:]))


def inside(p: Path) -> str:
    return f"/work/{p.resolve().relative_to(ROOT)}"


def orfs(plat: Platform, top: str, nick: str, variant: str, files: list[Path], sdc: Path, util: int,
         stage: str, log: Path, threads: int) -> Path:
    base = f"/work/build/orfs/{{}}/{plat.name}/{nick}/{variant}"
    target = dict(synth="synth", cts="cts", finish=base.format("logs") + "/6_report.log")[stage]
    make = ["make", "-C", FLOW, "DESIGN_CONFIG=/work/backend/desync/config.mk", "WORK_HOME=/work/build/orfs",
            f"PLATFORM={plat.name}", f"DESIGN_NAME={top}", f"DESIGN_NICKNAME={nick}", f"FLOW_VARIANT={variant}",
            "VERILOG_FILES=" + " ".join(inside(f) for f in files), f"SDC_FILE={inside(sdc)}",
            f"CORE_UTILIZATION={util}", f"NUM_CORES={threads}", *plat.flags]
    try:
        docker([*make, target], log=log)
    except RuntimeError:
        if stage == "synth" or "RSZ-3006" not in log.read_text():
            raise
        # The repair wants to buffer in front of a protected comparator: repair by sizing only.
        docker([*make, "SETUP_MOVE_SEQUENCE=unbuffer,sizeup,swap", target], log=log)
    return ROOT / "build/orfs/results" / plat.name / nick / variant


def clocks(plat: Platform, net: Network, period: float, roots: tuple[str, str] = ("u_fire", "u_tree")) -> list[str]:
    """One clock per controller, with the gates of the phase register and of the click tree as its sources."""
    lines = [f"create_clock -name ck_{n} -period {period} [get_pins -quiet {{{' '.join(f'u_ctl_{n}.{r}/{plat.out}' for r in roots)}}}]"
             for n in net.nodes]
    return lines + ["set_propagated_clock [all_clocks]", f"create_clock -name ck_io -period {period}",
                    "set_input_delay 0 -clock ck_io [all_inputs]", "set_output_delay 0 -clock ck_io [all_outputs]"]


def place_sdc(plat: Platform, net: Network, period: float, credit: float, path: Path, limits: dict | None = None) -> None:
    """Constraints for optimisation.

    One period is the budget of every data path, less what the handshakes of a skipping, input or
    output dependency take from it (``limits``, see granularity.budgets).
    """
    lines = clocks(plat, net, period)
    lines += ["set_false_path -from [get_ports rst_n]",
              "set_false_path -hold -from [get_clocks ck_io]", "set_false_path -hold -to [get_clocks ck_io]"]
    # The successor's acknowledge separates captures from the next launch. Its guaranteed
    # part is credited here and re-checked on extracted parasitics.
    if credit:
        for i, j in net.deps:
            if i != j and i != IN and j != OUT:
                lines.append(f"set_min_delay {-credit} -from [get_clocks ck_{i}] -to [get_clocks ck_{j}]")
    # An unconstrained handshake output gets the smallest and slowest buffer. An output is held until
    # its acknowledge returns, so the handshake has to fit into the budget of the output data as well.
    if not limits and any(n == SINK for n in net.nodes):
        lines.append(f"set_output_delay {plat.handshake} -clock ck_io [all_outputs]")
        lines.append("set_output_delay 0 -clock ck_io [get_ports hs_*_o]")
    ports = lambda d: "[get_ports -quiet {%s}]" % " ".join(limits["ports"][d]) if limits["ports"][d] else ""
    for (i, j), limit in (limits or {}).get("budget", {}).items():
        a, b = (ports("input") if i == IN else f"[get_clocks ck_{i}]"), (ports("output") if j == OUT else f"[get_clocks ck_{j}]")
        if limit < period and a and b:
            lines.append(f"set_max_delay {limit:.4f} -from {a} -to {b}")
    lines.append(f"set_max_delay {plat.handshake} -ignore_clock_latency -to [get_ports hs_*_o]")
    path.write_text("\n".join(lines) + "\n")


def cut_spef(plat: Platform, spef: Path, out: Path) -> None:
    """Move the output pin of every click gate to its twin (see measure.tcl)."""
    text = spef.read_text()
    fires = re.findall(r"^\*(\d+) (u_ctl_\S*?u_)(fire|tree)$", text, re.M)
    top = 1 + max(int(n) for n in re.findall(r"^\*(\d+) \S+$", text, re.M))
    new = {old: str(top + k) for k, (old, *_) in enumerate(fires)}
    twin = dict(fire="root", tree="troot")
    names = "".join(f"*{new[old]} {prefix}{twin[gate]}\n" for old, prefix, gate in fires)
    text = text.replace("*NAME_MAP\n", "*NAME_MAP\n" + names, 1)
    text = re.sub(rf"\*(\d+):{plat.out}\b", lambda m: f"*{new.get(m[1], m[1])}:{plat.out}", text)
    out.write_text(text)


def merge_sdf(cut: Path, out: Path) -> None:
    """Give the click gates the delays of their twins again."""
    text = cut.read_text()
    text = re.sub(r" \(CELL\n  \(CELLTYPE \"[^\"]*\"\)\n  \(INSTANCE u_ctl_\S*u_(?:fire|tree)\)\n.*?\n \)\n", "", text, flags=re.S)
    text = re.sub(r"^ *\(INTERCONNECT aeda_root .*\n", "", text, flags=re.M)
    out.write_text(text.replace("u_root", "u_fire").replace("u_troot", "u_tree"))


def tree_offsets(plat: Platform, net: Network, sdf: str) -> dict[object, tuple[float, float]]:
    """Rising click of u_tree minus that of u_fire, whose inputs are the same two nets: wire and gate."""
    wire = {(name, pin): float(v) for name, pin, v in re.findall(
        r"\(INTERCONNECT \S+ (u_ctl_\w+?\\?\.u_(?:fire|tree))[./](\w+) \((?:[\d.]+:)*([\d.]+)\)", sdf)}
    gate = {}
    for name, body in re.findall(r"\(INSTANCE (u_ctl_\w+?\\?\.u_t?root)\)(.*?)\n \)", sdf, re.S):
        gate[name] = {pin: float(v) for pin, v in re.findall(r"\(IOPATH (\w+) \w+ \((?:[\d.]+:)*([\d.]+)\)", body)}
    out = {}
    for n in net.nodes:
        stem = next((name[:-7] for name in gate if re.fullmatch(rf"u_ctl_{n}\\?\.u_troot", name)), None)
        if stem is None:                   # a controller without registers
            out[n] = (0.0, 0.0)
            continue
        late = [gate[stem + "u_troot"][p] - gate[stem + "u_root"][p] + wire[stem + "u_tree", p] - wire[stem + "u_fire", p]
                for p in plat.fire]
        out[n] = (min(late), max(late))
    return out


def shift_to_tree(m: dict, offset: dict) -> None:
    """Refer the data paths, measured between tree roots, to the clicks of the phase registers."""
    zero = (0.0, 0.0)
    for (i, j), need in m["required"].items():
        a, b = offset.get(i, zero), offset.get(j, zero)
        if need is not None:
            m["required"][i, j] = need + (0.0 if i == j else a[1] - b[0])
        if m["hold"][i, j] is not None:
            m["hold"][i, j] += 0.0 if i == j else b[1] - a[0]


def tree_latency(plat: Platform, bits: int) -> float:
    """Expected click tree latency before there is a tree (fitted to placed sky130hd designs, in delay units)."""
    return plat.unit * (0.9 + 0.6 * math.log2(bits + 1)) if bits else 0.0


def queries(plat: Platform, net: Network, module: dict, period: float, sdc: Path, plan: Path, ideal: bool = False) -> list[tuple]:
    """Write the measurement constraints and the query plan; return the arc list.

    <sdc> holds the clocks, <sdc>.arcs the exceptions that make the comparator arcs visible: they
    are loaded after the data paths have been measured, because every exception slows the timer down.
    """
    fire = lambda n: "[get_pins {%s}]" % " ".join(f"u_ctl_{n}.u_fire/{p}" for p in plat.fire)
    start = lambda n: {IN: "[get_ports hs_req_i]", OUT: "[get_ports hs_ack_i]"}.get(
        n, f"[get_pins u_ctl_{n}.g.u_phase/CLK]")
    names = lambda d: "{" + " ".join(p for p, v in module["ports"].items()
                                     if v["direction"] == d and p not in ("clk", "rst_n")) + "}"
    arcs: list[tuple] = []
    specs: list[str] = []
    order: dict[object, list[int]] = {}
    for t in net.terms:
        order.setdefault(t.src, [])
        if t.buffers and t.buffers not in order[t.src]:
            order[t.src].append(t.buffers)
    # Before placement only the typical arc delay matters; a sample is enough in large networks.
    stride = -(-len(net.terms) // 300) if ideal and len(net.terms) > 600 else 1
    for t in net.terms[::stride]:
        spec = f"-from {start(t.src)}"
        if t.src == t.dst:
            taps = sorted(order[t.src])
            k = taps.index(t.buffers)
            seg = t.buffers - (taps[k - 1] if k else 0)
            seg = seg // 6 + seg % 6 if plat.unit < 0.2 else seg        # cells in delay_line_mixed.v
            spec += f" -through [get_pins u_dly_{t.src}_{k}.stage?{seg - 1}?.*u_dly/{plat.out}]"
        arcs.append(("term", t))
        specs.append(f"{spec} -to {fire(t.dst)}")
    if SINK in net.nodes:
        arcs.append(("out", None))
        specs.append(f"-from {start(SINK)} -to [get_ports hs_req_o]")
    if net.ack_source is not None:
        arcs.append(("in", None))
        specs.append(f"-from {start(net.ack_source)} -to [get_ports hs_ack_o]")
    for n in net.nodes if stride == 1 else ():
        arcs.append(("own", n))
        specs.append(f"-from {start(n)} -through [get_pins u_ctl_{n}.*u_cmp/{plat.cmp_phase}] -to {fire(n)}")
    for n in net.nodes:
        if net.gated(n) and stride == 1:
            arcs.append(("go", n))
            specs.append(f"-from [get_ports rst_n] -to {fire(n)}")
    lines = clocks(plat, net, period, ("u_root", "u_troot")) + ["set_input_transition 0.08 [get_ports aeda_root]"]
    if ideal:                              # after synthesis one gate drives all registers of a region
        design = analyze(module)
        lines = [x for x in lines if not x.startswith("set_propagated_clock")] + ["set_clock_transition 0.1 [all_clocks]"]
        for n in net.nodes:
            bits = sum(design.registers[r].width for r in net.groups[n]) if isinstance(n, int) and n < len(net.groups) else 0
            lines.append(f"set_clock_latency {tree_latency(plat, bits):.4f} [get_clocks ck_{n}]")
            lines.append(f"set_clock_latency 0 [get_pins u_ctl_{n}.g.u_phase/CLK]")
    sdc.write_text("\n".join(lines) + "\n")
    # Makes the AND inputs legal path endpoints.
    Path(f"{sdc}.arcs").write_text("".join(f"set_min_delay 0 {s}\nset_max_delay {period} {s}\n" for s in specs))
    deps = []
    for i, j in net.deps:
        a = f"-from [get_ports -quiet {names('input')}]" if i == IN else f"-from [get_clocks ck_{i}]"
        b = f"-to [get_ports -quiet {names('output')}]" if j == OUT else f"-to [get_clocks ck_{j}]"
        deps.append(f"[list {i} {j} [list {a}] [list {b}]]")
    deps.append("[list rst_n any [list -from [get_ports rst_n]] [list -to [all_clocks]]]")
    body = "set deps [list " + " \\\n  ".join(deps) + "]\n"
    body += "set arcs [list " + " \\\n  ".join(f"[list {k} [list {s}]]" for k, s in enumerate(specs)) + "]\n"
    plan.write_text(body)
    return arcs


def measure(plat: Platform, net: Network, module: dict, period: float, results: Path, out: Path, *,
            lib: str | None = None, stage: str = "finish", netlist: bool = False) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    arcs = queries(plat, net, module, period, out / "measure.sdc", out / "plan.tcl", ideal=stage == "synth")
    env = dict(LIB=lib or plat.lib, ODB=inside(results / dict(synth="1_synth.odb", cts="4_cts.odb", finish="6_final.odb")[stage]),
               SDC=inside(out / "measure.sdc"), PLAN=inside(out / "plan.tcl"), PERIOD=str(period), OUT=inside(out))
    if stage == "cts":
        env.update(PLACED=f"{FLOW}/platforms/{plat.name}/setRC.tcl", METAL_OPTION="5LM_1TM", CORNER="TC")
    if stage == "finish":
        cut_spef(plat, results / "6_final.spef", out / "cut.spef")
        env["SPEF"] = inside(out / "cut.spef")
    if netlist:
        env["NETLIST"] = "1"
    docker(["openroad", "-no_init", "-no_splash", "-exit", "/work/backend/desync/measure.tcl"], env, out / "measure.log")
    if netlist:
        merge_sdf(out / "cut.sdf", out / "final.sdf")
    number = lambda s: float(s) if s not in ("", "INF") else None
    sdf = (out / "cut.sdf").read_text()
    # Arcs end at the inputs of a click gate; its own delay comes from the twin that drives the net.
    fire = {}
    for name, body in re.findall(r"\(INSTANCE u_ctl_(\w+?)\\?\.u_root\)(.*?)\n \)", sdf, re.S):
        values = [float(v) for v in re.findall(r":([\d.]+):", " ".join(re.findall(r"IOPATH.*", body)))]
        fire[name] = (min(values), max(values))
    if stage == "synth":                   # as if every click gate drove a tree root only
        fire = {k: min(fire.values()) for k in fire}
    m: dict = dict(required={}, hold={}, term=[], own={}, go={}, summary={})
    known = {str(n): n for n in [*net.nodes, IN, OUT]}
    with (out / "data.tsv").open() as f:
        for r in csv.DictReader(f, delimiter="\t"):
            key = (known.get(r["src"], r["src"]), known.get(r["dst"], r["dst"]))
            m["required"][key], m["hold"][key] = number(r["required"]), number(r["hold_need"])
    if stage != "synth":
        shift_to_tree(m, tree_offsets(plat, net, sdf))
    measured: dict[int, tuple] = {}
    with (out / "arcs.tsv").open() as f:
        for (kind, what), r in zip(arcs, csv.DictReader(f, delimiter="\t"), strict=True):
            pair = (number(r["min"]), number(r["max"]))
            if pair[0] is None:
                raise ValueError(f"no timing path for {kind} {what}; see {out}")
            if kind == "term" or kind == "go":
                gate = fire[str(what.dst if kind == "term" else what)]
                pair = (pair[0] + gate[0], pair[1] + gate[1])
            if kind == "term":
                measured[id(what)] = pair
            elif kind in ("own", "go"):
                m[kind][what] = pair
            else:
                m[kind] = pair
    m["term"] = [measured.get(id(t)) for t in net.terms]
    for line in (out / "summary.tsv").read_text().splitlines():
        k, v = line.split("\t")
        m["summary"][k] = float(v)
    m["fire"] = {n: fire[str(n)] for n in net.nodes}
    m["lines"] = line_delays(net, sdf)
    return m


def graph(net: Network, m: dict, side: int) -> list[Edge]:
    edges = [Edge(t.src, t.dst, t.tokens, p[side]) for t, p in zip(net.terms, m["term"], strict=True)]
    if net.ack_source is not None:
        edges.append(Edge(net.ack_source, IN, 1, m["in"][side]))
    if SINK in net.nodes:
        edges.append(Edge(SINK, OUT, 0, m["out"][side]))
    return edges


def signoff(net: Network, m: dict) -> dict:
    """Bundling, hold, reset and controller-hazard slacks on the marked graph."""
    edges = graph(net, m, 0)
    tables = {s: longest(edges, s) for s in {d[0] for d in net.deps} | set(net.nodes) | {IN, OUT}
              if any(s in (e.src, e.dst) for e in edges)}
    rows, hold = [], []
    for d in net.deps:
        need = m["required"].get(d)
        if need is None:
            continue                       # a false dependency of the word-level analysis
        got = separation(edges, d, tables[d[0]])
        rows.append((d, need, got, got / need - 1))
        if d[0] != d[1] and m["hold"].get(d) is not None and d[1] != OUT:
            back = tables[d[1]].get(d[0], [None, None])[1 if d[0] == IN else 0]
            hold.append((d, back - m["hold"][d]))
        elif d[0] == d[1]:
            hold.append((d, -m["hold"][d]))
    # After phase j flips, every comparator of j must drop before a peer can answer.
    hazard = []
    for n in net.nodes:
        loop = [longest(edges, n)[n][1]] if n in tables else [None]
        if loop[0] is not None:
            hazard.append((n, loop[0] - m["fire"][n][0] - m["own"][n][1]))
    reset = None
    if m["go"] and m["required"].get(("rst_n", "any")) is not None:
        reset = min(p[0] for p in m["go"].values()) - m["required"]["rst_n", "any"]
    return dict(rows=rows, margin=min((r[3] for r in rows), default=math.inf), hold=min((h[1] for h in hold), default=math.inf),
                hazard=min((h[1] for h in hazard), default=math.inf), reset=reset,
                pulse=min(p[0] + m["fire"][n][0] for n, p in m["own"].items()), cycle=cycle_time(graph(net, m, 1))[0])


def line_delays(net: Network, sdf: str) -> list[float]:
    """Cell delay of the line in front of every comparator (the faster edge)."""
    segment: dict[tuple[str, int], float] = {}
    for src, k, body in re.findall(r"\(INSTANCE u_dly_(\w+?)_(\d+)\\?\.(?:stage|balance).*?\)(.*?)\n \)\n", sdf, re.S):
        values = [float(v) for v in re.findall(r":([\d.]+):", body)]
        segment[src, int(k)] = segment.get((src, int(k)), 0.0) + min(values)
    taps = {s: sorted({t.buffers for t in net.terms if t.src == s} - {0}) for s in {t.src for t in net.terms}}
    return [sum(segment[str(t.src), k] for k in range(taps[t.src].index(t.buffers) + 1)) if t.buffers else 0.0
            for t in net.terms]


def to_timing(plat: Platform, net: Network, m: dict, old: Timing) -> Timing:
    """Feed measured arcs back, split into the delay line and the fixed rest."""
    t = Timing(unit=old.unit, base=old.base, ack=old.ack, level=old.level, default_data=0.05)
    t.env = latency(net, m)[1]
    t.env_min = tuple(m[k][0] if k in m else 0.0 for k in ("in", "out"))
    used = [(d, x.buffers) for d, x in zip(m["lines"], net.terms) if x.buffers >= 6]
    if used:
        t.unit = sum(d for d, _ in used) / sum(n for _, n in used)
    for x, p, line in zip(net.terms, m["term"], m["lines"]):
        if p:
            t.arcs[x.src, x.dst, x.tokens] = max(0.0, p[0] - line)
    for d, v in m["required"].items():
        if v is not None:
            t.data[d] = v
    return t


def latency(net: Network, m: dict, shortest: bool = False) -> tuple[float, tuple[float, float, float]]:
    """Latency of an undelayed controller-to-controller arc; delays to the two ports and from a port to a controller.

    Medians by default, because a controller of the unreduced network may have a deep AND tree that
    merging removes. ``shortest`` gives the minima, for a lower bound that holds for this layout.
    """
    pick = (lambda v: min(v)) if shortest else (lambda v: sorted(v)[len(v) // 2])
    arcs = [(t.src in (IN, OUT), p[0]) for t, p in zip(net.terms, m["term"]) if p and not t.buffers and t.dst != JOIN]
    acks, entries = [d for port, d in arcs if not port], [d for port, d in arcs if port]
    ack = pick(acks) if acks else 0.0
    side = lambda k: (m[k][0] if shortest else sum(m[k]) / 2) if k in m else 0.0
    return ack, (side("in"), side("out"), pick(entries) if entries else ack)


def run_async(a, bench, plat: Platform, work: Path, source: Path) -> dict:
    module = json.loads(source.read_text())["modules"][bench.top + "_sync"]
    design = analyze(module)
    period = a.period or bench.period[plat.name]
    groups = partition(design, "scc" if a.policy == "timed" else a.policy, a.regions)
    full = build_network(design, groups, bench.top)
    if a.plain_delay:
        plat = replace(plat, unit=PLAIN_UNIT[plat.name])
    full.go_buffers = math.ceil(3.0 / plat.unit)
    cells = [ROOT / "cells" / plat.cells / f for f in ("click_node.v", "delay_line.v" if a.plain_delay else "delay_line_mixed.v")]
    nick = f"{a.bench}_{work.name}"
    shape = (lambda t: size_direct(full, t, a.margin)) if a.mode == "direct" else (
        lambda t: refine(minimize(full, t, a.margin), full, t, a.margin))
    timing, trace = Timing(unit=plat.unit, base=plat.base, default_data=0.6 * period), None
    top = bench.top + "_async"

    def build(net: Network, tag: str, stage: str) -> tuple[Path, Path]:
        d = work / tag
        d.mkdir(parents=True, exist_ok=True)
        rtl = emit(module, net, d / f"{top}.v")
        cert = certify(rtl, top)
        if not cert.ok:
            raise RuntimeError(f"certificate: {cert.problems[:3]}")
        place_sdc(plat, net, period, a.hold_credit, d / "place.sdc", limits)
        return d, orfs(plat, top, nick, tag, [*cells, rtl], d / "place.sdc", a.util or bench.util, stage, d / "orfs.log", a.threads)

    history, limits = [], None
    if a.policy == "timed":
        # Measure the finest partition after synthesis, then merge only what limits the cycle time.
        finest = size_direct(full, timing, a.margin)
        d, res = build(finest, "finest", "synth")
        mf = measure(plat, finest, module, period, res, d / "sta", stage="synth")
        seen = to_timing(plat, finest, mf, timing)
        need = {k: seen.required(k) * (1 + a.margin) for k in full.deps}
        ack, env = latency(finest, mf)
        (work / "finest.json").write_text(json.dumps(dict(
            groups=groups, required=[[*k, seen.required(k)] for k in full.deps], ack=ack, env=env, unit=seen.unit,
            margin=a.margin)))
        if a.stop == "synth":
            return dict(regions=len(groups), deps=len(full.deps), ack=ack)
        alone = cycle_bound(coarsen(need, {i: 0 for i in range(len(groups))}), ack, env)[0]
        groups, trace = merge_for_cycle(design, groups, need, ack, alone * (1 + a.slack), env)
        trace = dict(single=alone, target=alone * (1 + a.slack), ack=ack, env=env, steps=trace)
        print(f"{a.bench} {work.name}: {json.dumps(trace)}", flush=True)
        go, full = full.go_buffers, build_network(design, groups, bench.top)
        full.go_buffers = go
    direct = size_direct(full, timing, a.margin)
    d, res = build(direct, "synth", "synth")
    seen = measure(plat, direct, module, period, res, d / "sta", stage="synth")
    timing = to_timing(plat, direct, seen, timing)
    need = {k: timing.required(k) * (1 + a.margin) for k in full.deps}
    spare = budgets(need, *latency(direct, seen), period * (1 + a.margin))
    limits = dict(budget={k: v / (1 + a.margin) for k, v in spare.items()},
                  ports={d: [p for p, v in module["ports"].items() if v["direction"] == d and p not in ("clk", "rst_n")]
                         for d in ("input", "output")})
    net = shape(timing)
    extra, closed = 0.0, False
    trimmed, good = False, None                # good: a network that closed, while a shorter one is tried
    for attempt in range(1, a.max_tries + 2):  # the last round only routes a network that is known to close
        if attempt > a.max_tries and not (good and good[0] is net):
            break
        # Placement and clock trees decide most of the timing, so close there first and then route.
        shorter, tag = None, f"r{attempt}"
        if good and good[0] is net:
            tag = good[1]                      # the shorter network failed: go on from the placed one
        for stage in ("cts", "finish") if a.stop == "finish" else ("cts",):
            d, res = build(net, tag, stage)
            m = measure(plat, net, module, period, res, d / f"sta_{stage}", stage=stage, netlist=stage == a.stop)
            s = signoff(net, m)
            guard = 0.02 if stage == "cts" else 0.0
            closed = (s["margin"] >= a.margin + guard and s["hold"] >= 0 and s["hazard"] > 0
                      and (s["reset"] is None or s["reset"] >= 0))
            history.append(dict(attempt=attempt, stage=stage, **cost(net), ok=closed,
                                **{k: s[k] for k in ("margin", "hold", "hazard", "reset", "cycle")}))
            print(f"{a.bench} {work.name}: " + json.dumps(history[-1]), flush=True)
            if closed and stage == "cts" and s["margin"] > a.margin + 0.05 and not trimmed:
                # Placement turned out better than assumed: try shorter lines once before routing.
                trimmed = True
                measured = to_timing(plat, net, m, timing)
                measured.data = {k: v * 1.02 for k, v in measured.data.items()}
                shorter = shape(measured)
                if objective(shorter) < objective(net):
                    closed = False
                    break
                shorter = None
            if not closed:
                break
        if closed:
            break
        if shorter:
            good, net = (net, tag), shorter
            continue
        if good and good[0] is not net and stage == "cts":
            net = good[0]
            continue
        good = None
        if s["reset"] is not None and s["reset"] < 0:
            full.go_buffers = net.go_buffers + math.ceil(-s["reset"] / plat.unit) + 1
        extra = min(0.10, extra + 0.02)       # headroom for the next placement
        measured = to_timing(plat, net, m, timing)
        measured.data = {k: v * (1 + extra) for k, v in measured.data.items()}
        if attempt >= 3:                       # do not alternate between two networks: keep what earlier layouts needed
            measured.data = {k: max(v, timing.data.get(k, 0.0)) for k, v in measured.data.items()}
        for k, v in timing.arcs.items():
            measured.arcs.setdefault(k, v)
        timing = measured
        net = shape(timing)
    if not closed:
        raise RuntimeError(f"no closure after {a.max_tries} attempts: {history}")
    (d / "sta").exists() or (d / f"sta_{a.stop}").rename(d / "sta")
    corners = {}
    for name, lib in plat.corners.items() if a.stop == "finish" else ():
        mc = measure(plat, net, module, period * 3, res, d / f"sta_{name}", lib=lib, netlist=True)
        sc = signoff(net, mc)
        corners[name] = {k: sc[k] for k in ("margin", "hold", "hazard", "reset", "pulse", "cycle")}
    # What any correct network over this partition needs, with the delays of this layout.
    need = {k: v * (1 + a.margin) for k, v in m["required"].items() if v is not None and k in set(net.deps)}
    ack, env = latency(net, m, shortest=True)
    return dict(history=history, trace=trace, bound=cycle_bound(need, ack, env)[0], ack=ack,
                regions=len(net.groups), deps=len(net.deps), cost=cost(net),
                direct_cost=cost(size_direct(full, timing, a.margin)), summary=m["summary"],
                signoff={k: s[k] for k in ("margin", "hold", "hazard", "reset", "pulse", "cycle")},
                corners=corners, period=period, final=str(d.relative_to(ROOT)), results=str(res.relative_to(ROOT)))


def run_sync(a, bench, plat: Platform, work: Path, source: Path) -> dict:
    period = a.period or bench.period[plat.name]
    top = bench.top + "_sync"
    work.mkdir(parents=True, exist_ok=True)
    sdc = work / "place.sdc"
    sdc.write_text(f"create_clock -name clk -period {period} [get_ports clk]\nset_propagated_clock [all_clocks]\n"
                   f"create_clock -name ck_io -period {period}\nset_input_delay 0 -clock ck_io [all_inputs -no_clocks]\n"
                   "set_output_delay 0 -clock ck_io [all_outputs]\nset_false_path -from [get_ports rst_n]\n"
                   "set_false_path -hold -from [get_clocks ck_io]\nset_false_path -hold -to [get_clocks ck_io]\n")
    res = orfs(plat, top, f"{a.bench}_sync", "r1", [source.with_name(f"{top}.v")], sdc, a.util or bench.util, "finish",
               work / "orfs.log", a.threads)
    fmin = {}
    summary = {}
    for name, lib in {"typ": plat.lib, **plat.corners}.items():
        out = work / f"sta_{name}"
        out.mkdir(exist_ok=True)
        docker(["openroad", "-no_init", "-no_splash", "-exit", "/work/backend/desync/sync_measure.tcl"],
               dict(LIB=lib, ODB=inside(res / "6_final.odb"), SDC=inside(sdc), SPEF=inside(res / "6_final.spef"),
                    OUT=inside(out)), out / "measure.log")
        vals = dict(l.split("\t") for l in (out / "summary.tsv").read_text().splitlines())
        fmin[name] = period - float(vals["wns_max"])
        if name == "typ":
            summary = {k: float(v) for k, v in vals.items()}
    return dict(period=period, min_period=fmin, summary=summary, results=str(res.relative_to(ROOT)), final=str(work.relative_to(ROOT)))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bench")
    ap.add_argument("--platform", default="sky130hd", choices=PLATFORMS)
    ap.add_argument("--policy", default="level")
    ap.add_argument("--regions", type=int)
    ap.add_argument("--mode", default="min", choices=("min", "direct"))
    ap.add_argument("--sync", action="store_true", help="route the synchronous reference instead")
    ap.add_argument("--margin", type=float, default=0.20)
    ap.add_argument("--hold-credit", type=float, default=0.3)
    ap.add_argument("--plain-delay", action="store_true", help="single-cell delay lines, no fine steps or balancing")
    ap.add_argument("--slack", type=float, default=0.10, help="timed: allowed cycle time over the single region")
    ap.add_argument("--stop", default="finish", choices=("synth", "cts", "finish"),
                    help="cts: close on placement parasitics only (design-space sweeps); synth: with --policy timed, "
                         "only measure the finest partition for explore.py")
    ap.add_argument("--period", type=float)
    ap.add_argument("--util", type=int)
    ap.add_argument("--max-tries", type=int, default=8)
    ap.add_argument("--threads", type=int, default=2)
    a = ap.parse_args()
    fetch()
    bench, plat = benches()[a.bench], PLATFORMS[a.platform]
    base = ROOT / "build/desync" / plat.name / a.bench
    tag = "sync" if a.sync else f"{a.policy}{a.regions or ''}{round(100 * a.slack) if a.policy == "timed" and a.slack != 0.1 else ""}_{a.mode}" + ("_plain" if a.plain_delay else "") + (f"_{a.stop}" if a.stop != "finish" else "")
    work = base / tag
    begin = time.time()
    source = normalize(bench.files, bench.top, base / tag / "rtl", **bench.options)
    result = (run_sync if a.sync else run_async)(a, bench, plat, work, source)
    result.update(bench=a.bench, variant=tag, platform=plat.name, seconds=round(time.time() - begin), top=bench.top)
    (work / "result.json").write_text(json.dumps(result, indent=1))
    print(json.dumps({k: v for k, v in result.items() if k not in ("history",)}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
