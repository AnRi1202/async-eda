"""Delay-fault injection: where does the marked-graph sign-off say the circuit breaks, and where does it?

  /usr/bin/python3 backend/desync/faults.py build/desync/sky130hd/gcd/single_min [--jobs 3]

The request delay lines are sped up by a common factor in the SDF. The sign-off predicts the factor
at which the first bundling constraint reaches zero slack. The timed simulation reports the first
factor with a wrong token, a setup, hold or pulse-width violation, or a stopped handshake.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from async_eda.desync import Network                          # noqa: E402
from flow import PLATFORMS, measure, signoff                  # noqa: E402
from gatesim import simulate                                  # noqa: E402


def line_delays(net: Network, sdf: str) -> list[float]:
    """Cell delay of the line in front of every comparator (mean of both edges)."""
    segment: dict[tuple[str, int], float] = {}
    for src, k, body in re.findall(r"\(INSTANCE u_dly_(\w+?)_(\d+)\\?\.stage.*?\)(.*?)\n \)\n", sdf, re.S):
        values = [float(v) for v in re.findall(r":([\d.]+):", body)]
        segment[src, int(k)] = segment.get((src, int(k)), 0.0) + sum(values) / len(values)
    taps = {s: sorted({t.buffers for t in net.terms if t.src == s} - {0}) for s in {t.src for t in net.terms}}
    return [sum(segment[str(t.src), k] for k in range(taps[t.src].index(t.buffers) + 1)) if t.buffers else 0.0
            for t in net.terms]


def predict(net: Network, m: dict, lines: list[float], factor: float) -> float:
    scaled = dict(m, term=[(lo - (1 - factor) * d, hi - (1 - factor) * d) for (lo, hi), d in zip(m["term"], lines)])
    return signoff(net, scaled)["margin"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--step", type=float, default=0.05)
    a = ap.parse_args()
    result = json.loads((a.run / "result.json").read_text())
    plat, final = PLATFORMS[result["platform"]], ROOT / result["final"]
    net = Network.from_dict(json.loads((final / f"{result['top']}_async.network.json").read_text()))
    module = json.loads((a.run / "rtl" / f"{result['top']}_norm.json").read_text())["modules"][result["top"] + "_sync"]
    m = measure(plat, net, module, result["period"], ROOT / result["results"], final / "sta_fault")
    lines = line_delays(net, (final / "sta/final.sdf").read_text())
    low, high = 0.0, 1.0
    if predict(net, m, lines, 0.0) < 0:
        for _ in range(30):
            mid = (low + high) / 2
            low, high = (low, mid) if predict(net, m, lines, mid) >= 0 else (mid, high)
    factors = [round(1 - a.step * k, 4) for k in range(int(1 / a.step) + 1)]

    def outcome(f: float) -> str:
        try:
            run = simulate(result, factor=f, seeds=((0.0, 1),))["runs"][0]
        except Exception as e:                                # the bench stops a broken handshake
            return f"stopped: {str(e).splitlines()[-1][:60]}"
        return "wrong tokens" if not run["match"] else f"{run['violations']} violations" if run["violations"] else "ok"

    with ThreadPoolExecutor(a.jobs) as pool:
        seen = dict(zip(factors, pool.map(outcome, factors)))
    failing = [f for f, s in seen.items() if s != "ok"]
    out = dict(bench=result["bench"], variant=result["variant"], margin=result["signoff"]["margin"],
               predicted_factor=round(high, 3) if low or high < 1 else 0.0, first_failure=max(failing, default=None),
               false_pass=[f for f in failing if f >= high], outcomes=seen)
    (a.run / "faults.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out))
    return bool(out["false_pass"])


if __name__ == "__main__":
    raise SystemExit(main())
