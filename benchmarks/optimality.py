"""How far is the greedy network minimisation from the optimum?

  PYTHONPATH=src /usr/bin/python3 benchmarks/optimality.py [--cases 40] [--timeout 20]

Random small region graphs with random data delays are solved exactly by Z3 (SMT-LIB on stdin) for
the same constraints as ``async_eda.minimize`` and the same objective: tapped delay units plus
COMPARATOR per comparator (the area of a comparator with its AND gate in units).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from async_eda.desync import JOIN, SINK, build_network          # noqa: E402
from async_eda.minimize import COMPARATOR, Timing, minimize, objective, refine, size_direct   # noqa: E402
from async_eda.regions import IN, OUT, partition                # noqa: E402
from test_desync import random_design                           # noqa: E402

WEIGHT = COMPARATOR


def exact(net, timing: Timing, margin: float, timeout: int) -> tuple[str, float | None]:
    terms, out = net.terms, []
    start = size_direct(net, timing, margin)
    keep, buf = [f"k{i}" for i in range(len(terms))], [f"b{i}" for i in range(len(terms))]
    for i, t in enumerate(terms):
        out += [f"(declare-const k{i} Bool)", f"(declare-const b{i} Real)",
                f"(assert (and (>= b{i} {int(t.src == t.dst)}) (<= b{i} {max(1, max(u.buffers for u in start.terms))})))"]
        if t.src == OUT and t.dst == SINK:
            out.append(f"(assert k{i})")
    for n in net.nodes:
        out.append("(assert (or " + " ".join(keep[i] for i, t in enumerate(terms) if t.dst == n) + "))")
    sources = {t.src for t in terms}
    for s in sources:
        out += [f"(declare-const line_{s} Real)", f"(assert (>= line_{s} 0))"]
        out += [f"(assert (=> {keep[i]} (>= line_{s} {buf[i]})))" for i, t in enumerate(terms) if t.src == s]
    # (src, dst, tokens, kept?, delay)
    edges = [(t.src, t.dst, t.tokens, keep[i], f"(+ {timing.arc(t) - timing.unit * t.buffers:.4f} (* {timing.unit:.4f} {buf[i]}))")
             for i, t in enumerate(terms)]
    if net.ack_source is not None:
        edges.append((net.ack_source, IN, 1, "true", "0.0"))
    edges.append((SINK, OUT, 0, "true", "0.0"))
    nodes = {e[0] for e in edges} | {e[1] for e in edges}
    made: set = set()

    def reach(s):
        """Booleans r_s_v_t: a path with exactly t tokens exists; reals p_s_v_t: its length is at least p."""
        if s in made:
            return
        made.add(s)
        for v in nodes:
            for t in (0, 1):
                out.extend([f"(declare-const r_{s}_{v}_{t} Bool)", f"(declare-const p_{s}_{v}_{t} Real)"])
        for v in nodes:
            for t in (0, 1):
                ways = [f"(and (= p_{s}_{v}_0 0.0))"] if v == s and t == 0 else []
                for a, b, k, kept, d in edges:
                    if b == v and t >= k:
                        q = f"{s}_{a}_{t - k}"
                        ways.append(f"(and {kept} r_{q} (<= p_{s}_{v}_{t} (+ p_{q} {d})))")
                out.append(f"(assert (=> r_{s}_{v}_{t} (or false {' '.join(ways)})))")

    for i, j in net.deps:
        need = f"{timing.required((i, j)) * (1 + margin):.4f}"
        reach(i)
        reach(j)
        ts = (0,) if i == IN else (1,) if i == j else (0, 1)
        out.append("(assert (or " + " ".join(f"(and r_{i}_{j}_{t} (>= p_{i}_{j}_{t} {need}))" for t in ts) + "))")
        if i != j:
            out.append(f"(assert (or r_{j}_{i}_0{f' r_{j}_{i}_1' if i == IN else ''}))")
    for a, b, k, kept, _ in edges:                 # every kept place holds at most one token
        if a != b:
            reach(b)
            out.append(f"(assert (=> {kept} (or r_{b}_{a}_0{f' r_{b}_{a}_1' if k == 0 else ''})))")
    total = " ".join([f"line_{s}" for s in sources] + [f"(ite {k} {WEIGHT} 0.0)" for k in keep])
    if JOIN in net.nodes:                          # a join of one region costs nothing: its phase is the acknowledge
        joins = [(keep[i], t.src) for i, t in enumerate(terms) if t.dst == JOIN]
        alone = [f"(and {k} " + " ".join(f"(not {o})" for o, _ in joins if o != k) + ")" for k, s in joins if s != OUT]
        total += f" (ite (or false {' '.join(alone)}) (- {WEIGHT}) 0.0)"
    text = "\n".join(out) + f"\n(define-fun total () Real (+ {total}))\n(minimize total)\n(check-sat)\n(eval total)\n"
    r = subprocess.run(["z3", f"-T:{timeout}", "-in"], input=text, text=True, stdout=subprocess.PIPE)
    lines = r.stdout.split("\n")
    if lines[0] != "sat":
        return lines[0], None
    m = re.search(r"\(/ ([\d.]+) ([\d.]+)\)|([\d.]+)", lines[1])
    return "sat", float(m[1]) / float(m[2]) if m[1] else float(m[3])


def case(job: tuple[int, int]) -> dict:
    seed, timeout = job
    rng = random.Random(seed)
    design = random_design(rng, 3 + seed % 8)
    net = build_network(design, partition(design, "scc"), "x")
    timing = Timing(unit=0.1, base=0.6, data={d: rng.uniform(0.5, 5) for d in net.deps})
    status, best = exact(net, timing, 0.2, timeout)
    got = {name: objective(minimize(net, timing, 0.2, prune=p, borrow=b))
           for name, p, b in (("greedy", True, True), ("borrow", False, True), ("prune", True, False))}
    got["refined"] = objective(refine(minimize(net, timing, 0.2), net, timing, 0.2))
    return dict(seed=seed, regions=len(net.groups), deps=len(net.deps), terms=len(net.terms), status=status, optimum=best,
                direct=objective(size_direct(net, timing, 0.2)), **got)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", type=int, default=40)
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--out", type=Path, default=ROOT / "build/desync/optimality.json")
    a = ap.parse_args()
    with ProcessPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(case, [(s, a.timeout) for s in range(a.cases)]))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rows, indent=1))
    solved = [r for r in rows if r["optimum"]]
    for r in rows:
        print(r)
    if any(r["refined"] < r["optimum"] - 1e-3 for r in solved):
        raise SystemExit("the greedy result beats the optimum: the two models differ")
    ratio = [r["refined"] / r["optimum"] for r in solved]
    print(f"{len(solved)}/{len(rows)} solved to optimality; refined/optimum mean {sum(ratio) / len(ratio):.3f}, max {max(ratio):.3f}, "
          f"optimal in {sum(x < 1.0005 for x in ratio)}; greedy/optimum mean "
          f"{sum(r['greedy'] / r['optimum'] for r in solved) / len(solved):.3f}; direct/optimum mean "
          f"{sum(r['direct'] / r['optimum'] for r in solved) / len(solved):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
