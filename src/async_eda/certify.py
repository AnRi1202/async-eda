"""Check a generated Verilog netlist without trusting the generator.

The checker reads only the emitted Verilog.  It rebuilds the marked graph from
the comparator connections and tests the hypotheses of the flow-equivalence
theorem:

  C1  no token-free cycle (the network is live)
  C2  every comparator place holds at most one token (phases never alias)
  C3  for every data dependency i -> j there is a causal path with at most one
      token from i to j, and a token-free path from j back to i, so j(k+1)
      captures exactly the k-th value of i
  C4  all registers of a region share one click and the common reset

Delays (bundling) are the business of static timing analysis.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .marked_graph import Edge, min_tokens, token_free_cycle, unsafe_edges
from .netlist import is_ff_type
from .regions import IN, OUT, analyze, run_yosys

_BLACKBOX = """
(* blackbox *) module click_node #(parameter N=1, E=0, EQ=0)
  (input rst_n, input [N-1:0] peer, input [(E>0?E:1)-1:0] en, output phase, click); endmodule
(* blackbox *) module delay_line #(parameter N=1) (input a, output y); endmodule
"""


@dataclass
class Certificate:
    regions: int
    registers: int
    dependencies: int
    comparators: int
    delay_cells: int
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


def read_control(path: str | Path, top: str) -> dict:
    path = Path(path).resolve()
    with TemporaryDirectory(dir=path.parent) as tmp:
        (Path(tmp) / "box.v").write_text(_BLACKBOX)
        run_yosys(f'read_verilog -sv box.v "{path}"; hierarchy -top {top}; proc; opt -nosdff -nodffe; '
                  "write_json x.json", Path(tmp))
        return json.loads((Path(tmp) / "x.json").read_text())["modules"][top]


def check_network(edges: list[Edge], deps: set[tuple], sink, *, autonomous: bool = False) -> list[str]:
    """Conditions C1-C3 on a comparator graph closed by the environment."""
    cycle = token_free_cycle(edges)
    if cycle:
        return [f"C1 deadlock: token-free cycle through {cycle}"]
    problems = [f"C2 {e.src} -> {e.dst}: place can hold more than one token" for e in unsafe_edges(edges)]
    for i, j in sorted(deps, key=str):
        if i == j:
            if autonomous and not any((e.src, e.dst, e.tokens) == (i, i, 1) for e in edges):
                problems.append(f"C3 {i}: autonomous region has no cycle delay")
            continue
        if autonomous:
            problems.append(f"C3 {i} -> {j}: dependency outside an autonomous region")
            continue
        if min_tokens(edges, i, 1).get(j, 9) > (0 if i == IN else 1):
            problems.append(f"C3 {i} -> {j}: capture is not ordered after launch")
        # The holder of the data must not move on before the capture; outputs are held until hs_ack_i.
        back = min_tokens(edges, OUT if j == sink else j, 1).get(i, 9)
        if back > (1 if i == IN else 0):
            problems.append(f"C3 {i} -> {j}: launch may overwrite before capture")
    return problems


def certify(path: str | Path, top: str) -> Certificate:
    m = read_control(path, top)
    ports, cells = m["ports"], m["cells"]
    problems: list[str] = []
    nodes = {n: c for n, c in cells.items() if c["type"].split("\\")[-1] == "click_node"
             or c["type"].startswith("$paramod") and "click_node" in c["type"]}
    lines = {n: c for n, c in cells.items() if "delay_line" in c["type"]}
    source = {c["connections"]["y"][0]: c["connections"]["a"][0] for c in lines.values()}
    owner = {c["connections"]["phase"][0]: n for n, c in nodes.items()}
    click = {c["connections"]["click"][0]: n for n, c in nodes.items()}
    env = {ports[p]["bits"][0]: e for p, e in (("hs_req_i", IN), ("hs_ack_i", OUT)) if p in ports}
    rst = ports["rst_n"]["bits"]

    def trace(bit):
        seen = set()
        while bit in source and bit not in seen:
            seen.add(bit)
            bit = source[bit]
        return owner.get(bit) or env.get(bit)

    edges: list[Edge] = []
    for n, c in nodes.items():
        par, conn = c["parameters"], c["connections"]
        width = int(par["N"], 2)
        eq = par["EQ"].rjust(width, "0")[::-1]
        if conn["rst_n"] != rst:
            problems.append(f"C4 {n}: controller reset is not rst_n")
        for k, bit in enumerate(conn["peer"]):
            src = trace(bit)
            if src is None:
                problems.append(f"C1 {n}: comparator {k} has no phase source")
            else:
                edges.append(Edge(src, n, int(eq[k])))
    if "hs_ack_o" in ports:
        edges.append(Edge(owner.get(ports["hs_ack_o"]["bits"][0]), IN, 1))
    sink = owner.get(ports["hs_req_o"]["bits"][0]) if "hs_req_o" in ports else None
    if sink:
        edges.append(Edge(sink, OUT, 0))

    region = {}
    data = dict(m, cells={n: c for n, c in cells.items() if n not in nodes and n not in lines},
                ports={p: v for p, v in ports.items() if not p.startswith("hs_")})
    for n, c in data["cells"].items():
        if is_ff_type(c["type"]):
            region[n] = click.get(c["connections"]["CLK"][0])
            if region[n] is None:
                problems.append(f"C4 {n}: register is not clocked by a click")
            if c["connections"].get("ARST") != rst:
                problems.append(f"C4 {n}: register reset is not rst_n")
    design = analyze(data)
    deps = {(IN if s == IN else region[s], region[r.cell]) for r in design.registers.values() for s in r.sources}
    if sink:
        deps |= {(IN if s == IN else region[s], sink) for s in design.outputs}

    problems += check_network(edges, deps, sink, autonomous=not env)
    return Certificate(len(set(region.values())), len(region), len([d for d in deps if d[0] != d[1]]),
                       sum(len(c["connections"]["peer"]) for c in nodes.values()),
                       sum(int(c["parameters"]["N"], 2) for c in lines.values()), problems)
