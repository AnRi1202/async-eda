"""Region count against cycle time and control area, from measured delays and without layout.

  /usr/bin/python3 backend/desync/explore.py build/desync/sky130hd/cordic/timed_min

Reads the delays that ``flow.py --policy timed`` measured on the finest partition after synthesis
and evaluates every partition policy on them: the lower bound on the cycle time of any correct
network, the predicted cycle of the direct and the minimised network and their size.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]
from async_eda.desync import build_network                                                  # noqa: E402
from async_eda.granularity import coarsen, cycle_bound, merge_for_cycle                     # noqa: E402
from async_eda.minimize import Timing, cost, minimize, objective, predicted_cycle, size_direct   # noqa: E402
from async_eda.regions import analyze, partition                                            # noqa: E402

LARGEST = 1300                          # comparators up to which the control is minimised as well
GREEDY = (2, 3, 4, 6, 8, 12, 16, 24, 32, 48)
SLACK = (0.0, 0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.75, 1.0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path)
    a = ap.parse_args()
    d = json.loads((a.run / "finest.json").read_text())
    source = next((a.run / "rtl").glob("*_norm.json"))
    top = source.name.removesuffix("_norm.json")
    design = analyze(json.loads(source.read_text())["modules"][top + "_sync"])
    scale = 1 + d["margin"]
    finest, ack, env = d["groups"], d["ack"], tuple(d["env"])
    need = {(i, j): v * scale for i, j, v in d["required"]}
    alone = cycle_bound(coarsen(need, {i: 0 for i in range(len(finest))}), ack, env)[0]
    choices = [("scc", finest), ("level", partition(design, "level")), ("single", partition(design, "single"))]
    choices += [("greedy", partition(design, "greedy", k)) for k in GREEDY if k < len(finest)]
    choices += [("timed", merge_for_cycle(design, finest, need, ack, alone * (1 + s), env)[0]) for s in SLACK]
    rows, seen = [], set()
    width = lambda g: sum(design.registers[r].width for r in g)
    for policy, groups in choices:
        key = (policy, tuple(sorted(tuple(sorted(g)) for g in groups)))
        if key in seen:
            continue
        seen.add(key)
        where = {r: i for i, g in enumerate(groups) for r in g}
        coarse = coarsen(need, {i: where[g[0]] for i, g in enumerate(finest)})
        full = build_network(design, groups, top)
        timing = Timing(unit=d["unit"], base=ack, level=0.0, env=env, env_min=env, data={k: v / scale for k, v in coarse.items()},
                        arcs={(t.src, t.dst, t.tokens): ack for t in full.terms})
        begin = time.time()
        direct = size_direct(full, timing, d["margin"])
        small = minimize(full, timing, d["margin"]) if len(full.terms) <= LARGEST else None
        rows.append(dict(policy=policy, regions=len(groups), largest_bits=max(map(width, groups)),
                         bound=cycle_bound(coarse, ack, env)[0], direct_cycle=predicted_cycle(direct, timing),
                         min_cycle=small and predicted_cycle(small, timing), direct=cost(direct), min=small and cost(small),
                         direct_area=objective(direct), min_area=small and objective(small), seconds=time.time() - begin))
        r = {k: math.nan if v is None else v for k, v in rows[-1].items()}
        print(f"{policy:7} {r['regions']:3} regions  bound {r['bound']:.2f}  direct {r['direct_cycle']:.2f}  "
              f"min {r['min_cycle']:.2f} ns  area {r['direct_area']:.0f} -> {r['min_area']:.0f}  {r['seconds']:.1f}s", flush=True)
    (a.run / "explore.json").write_text(json.dumps(dict(top=top, bits=width(design.registers), single=alone, ack=ack, rows=rows), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
