"""Desynchronise a Verilog design with arbitrary register dependencies.

  python3 -m async_eda.convert gcd gcd.v --reset reset --out build/gcd --check

writes <top>_sync.v (the normalised reference), <top>_async.v and <top>_async.network.json, and
checks the certificate of the emitted netlist. ``--check`` also simulates both circuits with random
inputs under several environment timings and compares every output token.

Without layout all data paths are assumed to take ``--delay`` ns. ``--delays`` reads measured ones:
{"i,j": ns, ...} for regions i and j of the chosen partition, or "in" and "out" for the ports.
backend/desync/flow.py measures and closes them on a placed and routed design.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .certify import certify
from .desync import build_network, emit
from .flowcheck import run_iverilog
from .granularity import coarsen, cycle_bound, merge_for_cycle
from .minimize import Timing, cost, minimize, predicted_cycle, refine, size_direct
from .regions import IN, OUT, POLICIES, analyze, normalize, partition
from .testbench import async_bench, data_ports, random_vectors, sync_bench, write_vectors

CELLS = Path(__file__).resolve().parents[2] / "cells"


def simulate(module: dict, net, rtl: Path, out: Path, vectors: int) -> list[bool]:
    """Output tokens of both circuits, for four environment timings."""
    top = net.top
    ins, _ = data_ports(module)
    write_vectors(out / "vec.hex", ins, random_vectors(ins, vectors, 1))
    plus = [f"+vec={(out / 'vec.hex').resolve()}"]
    (out / "tb_sync.v").write_text(sync_bench(module, f"{top}_sync", vectors))
    want = run_iverilog([out / "tb_sync.v", out / f"{top}_sync.v"], out, "sync", top="tb", plusargs=plus).read_text()
    same = []
    for jitter, seed in ((0.0, 1), (0.5, 2), (5.0, 3), (30.0, 4)):
        (out / "tb_async.v").write_text(async_bench(module, f"{top}_async", vectors, jitter=jitter, seed=seed,
                                                    has_in=net.ack_source is not None))
        got = run_iverilog([out / "tb_async.v", rtl, CELLS / "click_node.v", CELLS / "delay_line.v"], out, "async",
                           top="tb", plusargs=plus).read_text()
        same.append(got == want and len(got.splitlines()) == vectors)
    return same


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="async_eda.convert", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("top")
    ap.add_argument("sources", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="output directory")
    ap.add_argument("--clock", default="clk")
    ap.add_argument("--reset", help="reset port; found automatically if it is an asynchronous reset")
    ap.add_argument("--reset-low", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--include", action="append", default=[], type=Path)
    ap.add_argument("--define", action="append", default=[], metavar="NAME[=VALUE]")
    ap.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    ap.add_argument("--policy", default="timed", choices=(*POLICIES, "timed"))
    ap.add_argument("--regions", type=int, help="number of regions for --policy greedy")
    ap.add_argument("--slack", type=float, default=0.10, help="timed: allowed cycle time over one region")
    ap.add_argument("--direct", action="store_true", help="keep one request and acknowledge per dependency")
    ap.add_argument("--margin", type=float, default=0.20)
    ap.add_argument("--delay", type=float, default=2.0, help="assumed data delay in ns")
    ap.add_argument("--delays", type=Path, help="JSON file with data delays per dependency")
    ap.add_argument("--check", action="store_true", help="simulate against the reference")
    ap.add_argument("--vectors", type=int, default=300)
    a = ap.parse_args(argv)
    try:
        return convert(a)
    except ValueError as e:                    # unsupported RTL: the message says what and where
        print(f"async_eda.convert: {e}", file=sys.stderr)
        return 2


def convert(a: argparse.Namespace) -> int:
    norm = normalize(a.sources, a.top, a.out, clock=a.clock, reset=a.reset, reset_low=a.reset_low, includes=[i.resolve() for i in a.include], defines=a.define,
                     params={k: int(v) for k, v in (p.split("=") for p in a.param)})
    module = json.loads(norm.read_text())["modules"][f"{a.top}_sync"]
    design = analyze(module)
    known = json.loads(a.delays.read_text()) if a.delays else {}
    key = lambda s: s if s in (IN, OUT) else int(s)
    data = {tuple(key(x) for x in k.split(",")): v for k, v in known.items()}
    timing = Timing(default_data=a.delay, data=data)
    groups = partition(design, "scc" if a.policy == "timed" else a.policy, a.regions)
    if a.policy == "timed":
        need = {d: timing.required(d) * (1 + a.margin) for d in build_network(design, groups, a.top).deps}
        one = cycle_bound(coarsen(need, {i: 0 for i in range(len(groups))}), timing.ack)[0]
        finest, (groups, _) = groups, merge_for_cycle(design, groups, need, timing.ack, one * (1 + a.slack))
        where = {r: i for i, g in enumerate(groups) for r in g}
        timing.data = {d: v / (1 + a.margin) for d, v in coarsen(need, {i: where[g[0]] for i, g in enumerate(finest)}).items()}
    full = build_network(design, groups, a.top)
    direct = size_direct(full, timing, a.margin)
    net = direct if a.direct else refine(minimize(full, timing, a.margin), full, timing, a.margin)
    rtl = emit(module, net, a.out / f"{a.top}_async.v")
    cert = certify(rtl, f"{a.top}_async")
    bits = sum(r.width for r in design.registers.values())
    size, before = cost(net), cost(direct)
    print(f"{a.top}: {len(design.registers)} registers, {bits} bits, {len(net.groups)} regions, {len(net.deps)} dependencies")
    for i, g in enumerate(net.groups):
        names = [design.registers[r].name for r in g]
        print(f"  region {i}: {sum(design.registers[r].width for r in g)} bits  {', '.join(names[:6])}{' ...' if len(names) > 6 else ''}")
    print(f"control: {size['comparators']} comparators, {size['buffers']} delay units "
          f"(direct: {before['comparators']}, {before['buffers']}); predicted cycle {predicted_cycle(net, timing):.2f} ns")
    print("certificate: " + ("live, one-bounded, ordered" if cert.ok else "; ".join(cert.problems)))
    ok = cert.ok
    if a.check:
        same = simulate(module, net, rtl, a.out, a.vectors)
        ok &= all(same)
        print(f"simulation: {sum(same)}/{len(same)} environment timings give the {a.vectors} reference tokens")
    print(f"wrote {rtl}")
    return not ok


if __name__ == "__main__":
    raise SystemExit(main())
