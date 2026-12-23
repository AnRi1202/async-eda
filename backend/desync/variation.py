"""Random, independent delay variation of every cell of a routed design.

  /usr/bin/python3 backend/desync/variation.py build/desync/sky130hd/uart/timed_min [--samples 20] [--jobs 4]

Each sample scales the delays of every cell in the SDF by its own normal factor, control and delay
lines included, and simulates the circuit with all timing checks. Counts the samples in which a
token is wrong, a check fails or the handshake stops.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from gatesim import simulate, vary_cells                                       # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path)
    ap.add_argument("--samples", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--sigma", type=float, nargs="*", default=[0.05, 0.10, 0.20, 0.30])
    ap.add_argument("--vectors", type=int, default=100)
    a = ap.parse_args()
    result = json.loads((a.run / "result.json").read_text())

    def sample(job: tuple[float, int]) -> tuple[float, str, float | None]:
        sigma, k = job
        label = f"_s{sigma:.2f}_{k}"
        try:
            run = simulate(result, change=lambda s: vary_cells(s, sigma, random.Random(1000 * k + round(100 * sigma))), label=label,
                           seeds=((0.0, 1),), vectors=a.vectors)["runs"][0]
        except Exception as e:                                # the bench stops a broken handshake
            return sigma, f"stopped: {str(e).splitlines()[-1][:60]}", None
        finally:
            shutil.rmtree(ROOT / "build/desync" / result["platform"] / result["bench"] / result["variant"] / f"sim_typ{label}",
                          ignore_errors=True)
        return sigma, "wrong tokens" if not run["match"] else "violations" if run["violations"] else "ok", run["cycle"]

    with ThreadPoolExecutor(a.jobs) as pool:
        runs = list(pool.map(sample, [(s, k) for s in a.sigma for k in range(a.samples)]))
    rows = []
    for s in a.sigma:
        mine = [r for r in runs if r[0] == s]
        cycles = [r[2] for r in mine if r[1] == "ok"]
        rows.append(dict(sigma=s, samples=len(mine), failed=sum(r[1] != "ok" for r in mine), kinds=sorted({r[1] for r in mine} - {"ok"}),
                         cycle_mean=sum(cycles) / len(cycles) if cycles else None))
        print(json.dumps(rows[-1]), flush=True)
    (a.run / "variation.json").write_text(json.dumps(dict(bench=result["bench"], variant=result["variant"],
                                                          margin=result["signoff"]["margin"], rows=rows), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
