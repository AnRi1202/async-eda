"""How close is merge_for_cycle to the largest partition that meets a target cycle time?

  /usr/bin/python3 benchmarks/partition_optimality.py [--cases 200] [--jobs 2]

Every partition of small random region graphs is enumerated. Valid ones have an acyclic quotient;
the optimum is the largest number of regions whose cycle bound (with the input join) meets the target.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from async_eda.desync import build_network                                       # noqa: E402
from async_eda.granularity import coarsen, dependency_graph, merge_for_cycle     # noqa: E402
from async_eda.marked_graph import cycle_time, sccs                              # noqa: E402
from async_eda.regions import IN, OUT, partition                                 # noqa: E402
from test_desync import random_design                                            # noqa: E402

ACK, ENV, SLACK = 0.9, (0.4, 0.4, 0.3), (0.1, 0.25, 0.5)


def partitions(n: int):
    """Restricted growth strings: every partition of range(n) once."""
    def grow(prefix, top):
        if len(prefix) == n:
            yield tuple(prefix)
            return
        for v in range(top + 2):
            yield from grow([*prefix, v], max(top, v))
    yield from grow([0], 0)


def solve(seed: int) -> dict:
    rng = random.Random(seed)
    while True:
        design = random_design(rng, rng.randint(5, 10))
        groups = partition(design, "scc")
        if 5 <= len(groups) <= 9:
            break
    deps = build_network(design, groups, "x").deps
    need = {d: 1.2 * rng.uniform(0.6, 5) for d in deps}
    inner = [(i, j) for i, j in deps if IN != i != j != OUT]
    value = {}                                             # regions -> shortest cycle
    count = 0
    for labels in partitions(len(groups)):
        size, arcs = max(labels) + 1, {(labels[i], labels[j]) for i, j in inner if labels[i] != labels[j]}
        if len(sccs(range(size), lambda v: [b for a, b in arcs if a == v])) < size:
            continue
        count += 1
        cycle = cycle_time(dependency_graph(coarsen(need, dict(enumerate(labels))), ACK, ENV, join=True))[0]
        value[size] = min(cycle, value.get(size, cycle))
    alone, out = value[1], dict(seed=seed, components=len(groups), valid=count)
    for s in SLACK:
        target = alone * (1 + s)
        best = max((k for k, v in value.items() if v <= target + 1e-9), default=1)
        mine, _ = merge_for_cycle(design, groups, need, ACK, target, ENV)
        out[f"optimum_{s}"], out[f"found_{s}"] = best, len(mine)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", type=int, default=500)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--out", type=Path, default=ROOT / "build/desync/partition_optimality.json")
    a = ap.parse_args()
    with ProcessPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(solve, range(a.cases)))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rows, indent=1))
    for s in SLACK:
        gap = [r[f"optimum_{s}"] - r[f"found_{s}"] for r in rows]
        print(f"slack {s}: optimum in {gap.count(0)}/{len(gap)}, mean {statistics.mean(r[f'found_{s}'] for r in rows):.2f} of "
              f"{statistics.mean(r[f'optimum_{s}'] for r in rows):.2f} regions, worst gap {max(gap)}, below {min(gap)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
