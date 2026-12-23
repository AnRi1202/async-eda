"""Normalise synchronous RTL and partition its registers into click regions.

``normalize`` rewrites every flip-flop to $adff/$adffe with one active-low
asynchronous reset.  The reset value is the initial token of the register, so
the synchronous reference and the asynchronous circuit start from equal state.

``partition`` groups the registers.  Merging registers that depend on each
other cyclically is necessary (a cycle of fully populated click stages has no
token-free place to start from) and sufficient, so the strongly connected
components are the finest partition that needs no additional storage.
"""

from __future__ import annotations

import json
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .marked_graph import sccs
from .netlist import is_ff_type

POLICIES = ("scc", "level", "greedy", "single")
IN, OUT = "in", "out"            # environment endpoints in dependency graphs

_BITWISE = {"$not", "$pos", "$and", "$or", "$xor", "$xnor", "$mux", "$pmux", "$bwmux", "$_NOT_",
            "$tribuf"}
_IGNORED = {"$scopeinfo", "$print", "$check", "$assert", "$assume", "$cover", "$live", "$fair"}


def run_yosys(script: str, cwd: Path) -> str:
    r = subprocess.run(["yosys", "-Q", "-T", "-p", script], cwd=cwd, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode:
        raise ValueError("yosys: " + "\n".join(r.stdout.strip().splitlines()[-4:]))
    return r.stdout


def _bits(value: str, width: int) -> str:
    return value.rjust(width, "0")[-width:]


def _const(cell: dict, name: str) -> int:
    return int(cell["parameters"].get(name, "1").replace("x", "0"), 2)


class _Bits:
    def __init__(self, module: dict):
        used = [b for n in module["netnames"].values() for b in n["bits"]]
        used += [b for c in module["cells"].values() for v in c["connections"].values() for b in v]
        used += [b for p in module["ports"].values() for b in p["bits"]]
        self.next = 1 + max((b for b in used if isinstance(b, int)), default=1)

    def __call__(self, width: int = 1) -> list[int]:
        out = list(range(self.next, self.next + width))
        self.next += width
        return out


def normalize(sources: Iterable[str | Path], top: str, out_dir: str | Path, *, clock: str = "clk",
              reset: str | None = None, reset_low: bool | None = None,
              params: dict[str, int] | None = None, includes: Iterable[str | Path] = (),
              defines: Iterable[str] = ()) -> Path:
    """Write <top>_norm.json and <top>_sync.v with ports clk and rst_n; return the JSON path."""
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    flags = "".join(f' -I"{Path(i).resolve()}"' for i in includes) + "".join(f" -D{d}" for d in defines)
    reads = " ".join(f'"{Path(s).resolve()}"' for s in sources)
    chparam = "".join(f" -chparam {k} {v}" for k, v in (params or {}).items())
    run_yosys(f"read_verilog -sv{flags} {reads}; hierarchy -check -top {top}{chparam}; proc; flatten; "
              "opt -full; memory -nomap; memory_map; opt -full; wreduce; opt_clean; "
              f"rename -top {top}_flat; write_json flat.json", out)
    data = json.loads((out / "flat.json").read_text())
    module = data["modules"][f"{top}_flat"]
    ports, cells = module["ports"], module["cells"]

    if clock not in ports:
        raise ValueError(f"no clock port {clock}")
    clk = ports[clock]["bits"]
    ffs = {n: c for n, c in cells.items() if is_ff_type(c["type"])}
    if not ffs:
        raise ValueError("no registers")
    async_nets = {tuple(c["connections"]["ARST"]) for c in ffs.values() if "ARST" in c["connections"]}
    if reset is None:
        names = [p for p, v in ports.items() if v["direction"] == "input" and tuple(v["bits"]) in async_nets]
        if len(names) != 1:
            raise ValueError(f"name the reset port explicitly (asynchronous resets found: {names})")
        reset = names[0]
    if reset not in ports:
        raise ValueError(f"no reset port {reset}")
    rst = ports[reset]["bits"]
    if async_nets - {tuple(rst)}:
        raise ValueError("an asynchronous reset is not driven directly by the reset port")

    levels = set()
    for name, c in ffs.items():
        if c["type"] not in ("$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce"):
            raise ValueError(f"unsupported storage element {c['type']} ({name})")
        if c["connections"]["CLK"] != clk or not _const(c, "CLK_POLARITY"):
            raise ValueError(f"{name}: every register must use the rising edge of {clock}")
        for pin, pol in (("ARST", "ARST_POLARITY"), ("SRST", "SRST_POLARITY")):
            if c["connections"].get(pin) == rst:
                levels.add(_const(c, pol))
    if reset_low is not None:
        levels.add(int(not reset_low))
    if len(levels) != 1:
        raise ValueError("the reset polarity is ambiguous; pass reset_low explicitly")
    active = levels.pop()

    init: dict[int, str] = {}
    for n in module["netnames"].values():
        value = n["attributes"].get("init")
        if value is not None:
            for bit, v in zip(n["bits"], reversed(_bits(str(value), len(n["bits"])))):
                if v in "01":
                    init[bit] = v

    # Synchronous clears driven by ordinary logic go back into the datapath.
    clears = [n for n, c in ffs.items() if "SRST" in c["connections"] and c["connections"]["SRST"] != rst]
    for n in clears:
        cells[n]["attributes"]["aeda_clear"] = "1"
    if clears:
        (out / "marked.json").write_text(json.dumps(data))
        run_yosys("read_json marked.json; dffunmap -srst-only a:aeda_clear; opt_clean; write_json flat.json", out)
        data = json.loads((out / "flat.json").read_text())
        module = data["modules"][f"{top}_flat"]
        ports, cells = module["ports"], module["cells"]
        clk, rst = ports[clock]["bits"], ports[reset]["bits"]

    fresh = _Bits(module)
    rst_n = fresh()
    for name in [n for n, c in cells.items() if c["type"] in _IGNORED]:
        del cells[name]
    for name, c in cells.items():
        conn, par = c["connections"], c["parameters"]
        if not is_ff_type(c["type"]):
            continue
        width = len(conn["Q"])
        value = par.get("ARST_VALUE") or par.get("SRST_VALUE")
        value = _bits(value, width) if value else "".join(
            init.get(b, "0") for b in reversed(conn["Q"]))
        value = value.replace("x", "0")
        for pin in ("ARST", "SRST"):
            conn.pop(pin, None)
            c["port_directions"].pop(pin, None)
        for key in [k for k in par if k.startswith(("ARST", "SRST"))]:
            del par[key]
        c["type"] = "$adffe" if "EN" in conn else "$adff"
        par.update(ARST_POLARITY="0", ARST_VALUE=value)
        conn["ARST"] = rst_n
        c["port_directions"]["ARST"] = "input"
    # Outside reset the original reset is a constant for whatever logic still reads it.
    idle = str(1 - active)
    for c in cells.values():
        for pin, bits in c["connections"].items():
            c["connections"][pin] = [idle if b == rst[0] else b for b in bits]
    for p in ports.values():
        if p["direction"] == "output":
            p["bits"] = [idle if b == rst[0] else b for b in p["bits"]]
    for n in module["netnames"].values():
        n["attributes"].pop("init", None)
    del ports[reset], ports[clock]
    for name, bits in (("clk", clk), ("rst_n", rst_n)):
        if name in ports:
            raise ValueError(f"port name {name} is reserved for the normalised clock and reset")
        module["netnames"].pop(name, None)
        ports[name] = dict(direction="input", bits=bits)
        module["netnames"][name] = dict(hide_name=0, bits=bits, attributes={})
    (out / "marked.json").write_text(json.dumps({"modules": {f"{top}_sync": module}}))
    result = out / f"{top}_norm.json"
    run_yosys("read_json marked.json; opt -full -nosdff; opt_clean -purge; check -assert; "
              f"write_json {result.name}; write_verilog -noattr {top}_sync.v", out)
    for tmp in ("marked.json", "flat.json"):
        (out / tmp).unlink()
    return result


@dataclass
class Register:
    cell: str
    name: str
    width: int
    sources: set[str] = field(default_factory=set)   # register cells and IN


@dataclass
class Design:
    module: dict
    registers: dict[str, Register]
    outputs: set[str]                                # register cells and IN driving outputs

    def successors(self) -> dict[str, set[str]]:
        succ: dict[str, set[str]] = {r: set() for r in self.registers}
        for r in self.registers.values():
            for s in r.sources - {IN}:
                succ[s].add(r.cell)
        return succ


def analyze(module: dict) -> Design:
    """Register-to-register dependencies of a normalised module (bit sets, one topological sweep)."""
    ports, cells = module["ports"], module["cells"]
    names: dict[int, str] = {}
    for n, v in sorted(module["netnames"].items(), key=lambda kv: (kv[1].get("hide_name", 0), len(kv[0]))):
        for b in v["bits"]:
            names.setdefault(b, n)
    order = [n for n, c in cells.items() if is_ff_type(c["type"])]
    number = {n: i + 1 for i, n in enumerate(order)}     # bit 0 stands for the environment
    value: dict[int, int] = {}
    for p, v in ports.items():
        if v["direction"] == "input":
            for b in v["bits"]:
                value[b] = 0 if p in ("clk", "rst_n") else 1
        elif v["direction"] == "inout":
            raise ValueError("inout ports are unsupported")
    driver: dict[int, tuple[str, str, int]] = {}
    for n, c in cells.items():
        if n in number:
            for b in c["connections"]["Q"]:
                value[b] = 1 << number[n]
            continue
        for pin, d in c["port_directions"].items():
            if d == "output":
                for i, b in enumerate(c["connections"][pin]):
                    driver[b] = (n, pin, i)

    def inputs_of(bit: int) -> list[int]:
        n, pin, i = driver[bit]
        c = cells[n]
        conn, kind = c["connections"], c["type"]
        if kind in _BITWISE:
            got = []
            for p, bits in conn.items():
                if c["port_directions"][p] == "output":
                    continue
                if p == "S" and kind != "$bwmux":
                    got += bits
                elif kind == "$pmux" and p == "B":
                    got += bits[i::len(conn["Y"])]
                elif i < len(bits):
                    got.append(bits[i])
                elif bits:
                    got.append(bits[-1])                 # sign or zero extension
            return got
        return [b for p, bits in conn.items() if c["port_directions"][p] == "input" for b in bits]

    def resolve(bit) -> int:
        if isinstance(bit, str):
            return 0
        stack = [bit]
        active: set[int] = set()
        while stack:
            b = stack[-1]
            if b in value:
                stack.pop()
                continue
            if b not in driver:
                value[b] = 0
                continue
            ins = [x for x in inputs_of(b) if not isinstance(x, str)]
            missing = [x for x in ins if x not in value]
            if missing:
                if b in active:
                    raise ValueError("combinational loop")
                active.add(b)
                stack += missing
            else:
                acc = 0
                for x in ins:
                    acc |= value[x]
                value[b] = acc
                stack.pop()
        return value[bit]

    def decode(mask: int) -> set[str]:
        found = {IN} if mask & 1 else set()
        mask >>= 1
        i = 0
        while mask:
            low = (mask & -mask).bit_length() - 1
            found.add(order[i + low])
            mask >>= low + 1
            i += low + 1
        return found

    registers = {}
    for n in order:
        conn = cells[n]["connections"]
        mask = 0
        for b in conn["D"] + conn.get("EN", []):
            mask |= resolve(b)
        srcs = decode(mask)
        if "EN" in conn:                                  # a held value depends on itself
            srcs.add(n)
        registers[n] = Register(n, names.get(conn["Q"][0], n), len(conn["Q"]), srcs)
    mask = 0
    for p in ports.values():
        if p["direction"] == "output":
            for b in p["bits"]:
                mask |= resolve(b)
    return Design(module, registers, decode(mask))


def quotient(design: Design, groups: list[list[str]]) -> set[tuple[int, int]]:
    where = {r: i for i, g in enumerate(groups) for r in g}
    return {(where[s], where[r.cell]) for r in design.registers.values() for s in r.sources - {IN}}


def partition(design: Design, policy: str = "scc", max_regions: int | None = None) -> list[list[str]]:
    """Register groups in topological order.

    scc     strongly connected components, the finest partition without added storage
    level   components at equal depth share a region
    greedy  merge the pair that removes the most channels until ``max_regions`` remain
    single  one region
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy}")
    if policy == "single":
        return [list(design.registers)]
    succ = design.successors()
    groups = [sorted(c) for c in reversed(sccs(design.registers, lambda v: sorted(succ[v])))]
    if policy == "scc":
        return groups
    edges = {(i, j) for i, j in quotient(design, groups) if i != j}
    if policy == "level":
        depth = [0] * len(groups)
        for i, j in sorted(edges):                        # groups are in topological order
            depth[j] = max(depth[j], depth[i] + 1)
        merged: dict[int, list[str]] = defaultdict(list)
        for g, d in zip(groups, depth):
            merged[d] += g
        return [merged[d] for d in sorted(merged)]
    return _greedy(design, groups, edges, max_regions or 8)


def _greedy(design: Design, groups: list[list[str]], edges: set[tuple[int, int]], limit: int) -> list[list[str]]:
    """Contract pairs while the quotient stays acyclic, fewest remaining channels first."""
    member = {i: list(g) for i, g in enumerate(groups)}
    out: dict[int, set[int]] = {i: set() for i in member}
    inn: dict[int, set[int]] = {i: set() for i in member}
    for i, j in edges:
        out[i].add(j)
        inn[j].add(i)
    env_in = {i for i, g in member.items() if any(IN in design.registers[r].sources for r in g)}
    env_out = {i for i, g in member.items() if design.outputs & set(g)}

    def longer_path(a: int, b: int) -> bool:
        """Is there a path a -> ... -> b through a third region?"""
        stack = [x for x in out[a] if x != b]
        seen = set(stack)
        while stack:
            v = stack.pop()
            if b in out[v]:
                return True
            for w in out[v] - seen:
                seen.add(w)
                stack.append(w)
        return False

    def saving(a: int, b: int) -> int:
        shared = len(out[a] & out[b]) + len(inn[a] & inn[b])
        direct = (b in out[a]) + (a in out[b])
        return shared + direct + (a in env_in and b in env_in) + (a in env_out and b in env_out)

    while len(member) > limit:
        near = set()
        for v in member:
            around = out[v] | inn[v]
            near |= {(min(v, w), max(v, w)) for w in around}
            for x in inn[v]:
                near |= {(min(v, w), max(v, w)) for w in out[x] if w != v}
            for x in out[v]:
                near |= {(min(v, w), max(v, w)) for w in inn[x] if w != v}
        if not near:
            near = {(a, b) for a in member for b in member if a < b}
        size = {v: sum(design.registers[r].width for r in g) for v, g in member.items()}
        for a, b in sorted(near, key=lambda p: (-saving(*p), size[p[0]] + size[p[1]], p)):
            if not longer_path(a, b) and not longer_path(b, a):
                break
        else:
            break
        member[a] += member.pop(b)
        for table, other in ((out, inn), (inn, out)):
            table[a] = (table[a] | table.pop(b)) - {a, b}
            for v in other:
                if b in other[v]:
                    other[v].discard(b)
                    if v != a:
                        other[v].add(a)
        for env in (env_in, env_out):
            if b in env:
                env.discard(b)
                env.add(a)
    order = [c[0] for c in reversed(sccs(sorted(member), lambda v: sorted(out[v])))]
    return [member[v] for v in order]
