"""Build and emit click control networks for arbitrary register graphs."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

from .marked_graph import Edge
from .regions import IN, OUT, Design, analyze, partition, quotient, run_yosys

SINK, JOIN = "sink", "join"          # control-only nodes: output request, input acknowledge
PORTS = {IN: "hs_req_i", OUT: "hs_ack_i"}


@dataclass
class Term:
    """One comparator: ``dst`` waits for ``src``. tokens 1 = "equal", 0 = "differ"."""
    src: object
    dst: object
    tokens: int
    buffers: int = 0


@dataclass
class Network:
    top: str
    groups: list[list[str]]
    terms: list[Term]
    deps: list[tuple[object, object]]       # data dependencies between regions, IN and OUT
    go_buffers: int = 8
    enable: str | None = None               # output that qualifies an autonomous region
    nodes: list[object] = field(default_factory=list)
    ack_from: object = None                 # node whose phase is hs_ack_o, if not the join

    @property
    def ack_source(self):
        """Node whose phase is hs_ack_o, or None without data inputs."""
        if JOIN in self.nodes:
            return JOIN
        if self.ack_from is not None:
            return self.ack_from
        users = [d for s, d in self.deps if s == IN]
        return users[0] if users else None

    def edges(self, delay=lambda term: 0.0, env=(0.0, 0.0)) -> list[Edge]:
        """Marked graph of the comparators, closed by the environment."""
        out = [Edge(t.src, t.dst, t.tokens, delay(t)) for t in self.terms]
        if self.ack_source is not None:
            out.append(Edge(self.ack_source, IN, 1, env[0]))
        if SINK in self.nodes:
            out.append(Edge(SINK, OUT, 0, env[1]))
        return out

    def gated(self, node) -> bool:
        """Nodes that could click in reset, or as soon as the environment moves."""
        mine = [t for t in self.terms if t.dst == node]
        return all(t.tokens for t in mine) or any(t.src == IN for t in mine)

    def label(self, node) -> str:
        return str(node)

    def to_dict(self) -> dict:
        return dict(top=self.top, groups=self.groups, nodes=self.nodes, deps=self.deps,
                    go_buffers=self.go_buffers, enable=self.enable, ack_from=self.ack_from,
                    terms=[[t.src, t.dst, t.tokens, t.buffers] for t in self.terms])

    @classmethod
    def from_dict(cls, d: dict) -> "Network":
        return cls(d["top"], d["groups"], [Term(*t) for t in d["terms"]],
                   [tuple(x) for x in d["deps"]], d["go_buffers"], d["enable"], d["nodes"], d["ack_from"])


def build_network(design: Design, groups: list[list[str]], top: str, *, enable: str | None = None) -> Network:
    """One request and one acknowledge per dependency, before any minimisation."""
    where = {r: i for i, g in enumerate(groups) for r in g}
    pairs = sorted(quotient(design, groups))
    if enable is not None:
        if len(groups) != 1:
            raise ValueError("autonomous control needs the single-region policy")
        return Network(top, groups, [Term(0, 0, 1, 1)], [(0, 0)], enable=enable, nodes=[0])
    readers = sorted({where[r.cell] for r in design.registers.values() if IN in r.sources})
    drivers = sorted({where[r] for r in design.outputs - {IN}})
    mealy = IN in design.outputs
    terms, nodes = [], list(range(len(groups)))
    deps: list[tuple[object, object]] = list(pairs)
    for i, j in pairs:
        terms.append(Term(i, j, 1, 1))
        if i != j:
            terms.append(Term(j, i, 0))
    if not drivers and not mealy:
        raise ValueError("no output depends on a register or an input")
    nodes.append(SINK)
    for i in drivers:
        deps.append((i, OUT))
        terms += [Term(i, SINK, 1, 1), Term(OUT, i, 0)]
    terms.append(Term(OUT, SINK, 1))
    if readers or mealy:
        for j in readers:
            deps.append((IN, j))
            terms.append(Term(IN, j, 0, 1))
        if mealy:
            deps.append((IN, OUT))
            terms.append(Term(IN, SINK, 0, 1))
        if mealy or len(readers) > 1:
            nodes.append(JOIN)
            terms += [Term(j, JOIN, 0) for j in readers]
            if mealy:
                terms.append(Term(OUT, JOIN, 0))
    return Network(top, groups, terms, deps, nodes=nodes)


def emit(module: dict, net: Network, path: str | Path) -> Path:
    """Write the asynchronous module <top>_async. ``module`` is the normalised design."""
    m = copy.deepcopy(module)
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    used = set(m["ports"]) | set(m["netnames"]) | set(m["cells"])
    top_bit = 1 + max([b for n in m["netnames"].values() for b in n["bits"] if isinstance(b, int)]
                      + [b for p in m["ports"].values() for b in p["bits"] if isinstance(b, int)])

    def wire(name, direction=None):
        nonlocal top_bit
        if name in used:
            raise ValueError(f"generated name already exists: {name}")
        used.add(name)
        bits = [top_bit]
        top_bit += 1
        m["netnames"][name] = dict(hide_name=0, bits=bits, attributes={})
        if direction:
            m["ports"][name] = dict(direction=direction, bits=bits)
        return bits

    def cell(name, kind, params, conn, outputs):
        if name in used:
            raise ValueError(f"generated name already exists: {name}")
        used.add(name)
        m["cells"][name] = dict(hide_name=0, type=kind, parameters=params, attributes={}, connections=conn,
                                port_directions={p: "output" if p in outputs else "input" for p in conn})

    enable = None
    if net.enable is not None:
        enable = m["ports"].pop(net.enable)["bits"]
        for c in m["cells"].values():
            for pin, bits in c["connections"].items():
                if c["port_directions"][pin] == "input" and pin not in ("CLK", "ARST"):
                    c["connections"][pin] = ["1" if b == enable[0] else b for b in bits]
    del m["ports"]["clk"], m["netnames"]["clk"]
    rst = m["ports"]["rst_n"]["bits"]
    phase, click = {}, {}
    for n in net.nodes:
        phase[n], click[n] = wire(f"phase_{n}"), wire(f"click_{n}")
    for env in (IN, OUT):
        if any(t.src == env for t in net.terms):
            phase[env] = wire(PORTS[env], "input")
    if SINK in net.nodes:
        m["ports"]["hs_req_o"] = dict(direction="output", bits=phase[SINK])
    if net.ack_source is not None:
        m["ports"]["hs_ack_o"] = dict(direction="output", bits=phase[net.ack_source])

    # One tapped line per source serves all of its successors.
    tapped = {}
    for s in dict.fromkeys(t.src for t in net.terms):
        at, bits = 0, phase[s]
        tapped[s, 0] = bits
        for k, n in enumerate(sorted({t.buffers for t in net.terms if t.src == s} - {0})):
            nxt = wire(f"delayed_{s}_{k}")
            cell(f"u_dly_{s}_{k}", "delay_line", {"N": format(n - at, "032b")}, dict(a=bits, y=nxt), {"y"})
            tapped[s, n], at, bits = nxt, n, nxt
    go = None
    if any(net.gated(n) for n in net.nodes):
        go = wire("go")
        cell("u_dly_go", "delay_line", {"N": format(net.go_buffers, "032b")}, dict(a=rst, y=go), {"y"})
    for n in net.nodes:
        mine = [t for t in net.terms if t.dst == n]
        if not mine:
            raise ValueError(f"node {n} has no handshake")
        en = (go if net.gated(n) else []) + (enable or [])
        cell(f"u_ctl_{n}", "click_node",
             {"N": format(len(mine), "032b"), "E": format(len(en), "032b"),
              "EQ": "".join(str(t.tokens) for t in reversed(mine))},
             dict(rst_n=rst, peer=[tapped[t.src, t.buffers][0] for t in mine], en=en or ["1"],
                  phase=phase[n], click=click[n]), {"phase", "click"})
    for i, group in enumerate(net.groups):
        for reg in group:
            m["cells"][reg]["connections"]["CLK"] = click[i]
    name = net.top + "_async"
    tmp = path.with_suffix(".tmp.json")
    tmp.write_text(json.dumps({"modules": {name: m}}))
    run_yosys(f"read_json {tmp.name}; opt_expr; opt_clean; write_verilog -noattr {path.name}", path.parent)
    tmp.unlink()
    path.with_suffix(".network.json").write_text(json.dumps(net.to_dict(), indent=1))
    return path


def desynchronize(norm_json: str | Path, top: str, path: str | Path, *, policy: str = "scc",
                  max_regions: int | None = None, enable: str | None = None) -> tuple[Design, Network]:
    module = json.loads(Path(norm_json).read_text())["modules"][top + "_sync"]
    if enable is not None:
        policy = "single"
    design = analyze(module)
    net = build_network(design, partition(design, policy, max_regions), top, enable=enable)
    emit(module, net, path)
    return design, net
