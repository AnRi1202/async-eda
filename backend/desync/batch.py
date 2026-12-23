"""Run many flow.py / gatesim.py jobs side by side, resuming where an earlier batch stopped.

  /usr/bin/python3 backend/desync/batch.py --platform sky130hd --set sync|main|pareto|ablation|dse|synth|plain|sim|lec [--jobs 3] [bench ...]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]
from designs import benches                                                    # noqa: E402

VARIANTS = {
    "sync": [("sync", ["--sync"])],
    "main": [("single_min", ["--policy", "single"]), ("timed_min", ["--policy", "timed"]),
             ("level_min", ["--policy", "level"]), ("scc_min", ["--policy", "scc"])],
    "ablation": [("level_direct", ["--policy", "level", "--mode", "direct"]),
                 ("scc_direct", ["--policy", "scc", "--mode", "direct"])],
    "dse": [(f"greedy{k}_min_cts", ["--policy", "greedy", "--regions", str(k), "--stop", "cts"]) for k in (2, 3, 4, 6, 9, 14, 24)]
           + [(f"{p}_min_cts", ["--policy", p, "--stop", "cts"]) for p in ("single", "level", "scc")]
           + [(f"timed{x if x != 10 else str()}_min_cts", ["--policy", "timed", "--slack", str(x / 100), "--stop", "cts"]) for x in (3, 10, 25, 50)],
    "pareto": [(f"timed{x}_min", ["--policy", "timed", "--slack", str(x / 100)]) for x in (25, 50)],
    "synth": [("timed_min_synth", ["--policy", "timed", "--stop", "synth"])],
    "plain": [("level_min_plain_cts", ["--policy", "level", "--plain-delay", "--stop", "cts"])],
}
ONE_SCC = {"gcd", "riscv32i"}                 # every policy yields the same single region


def run(name: str, cmd: list[str], done: Path, log: Path) -> str:
    if done.exists():
        return f"skip {name}"
    log.parent.mkdir(parents=True, exist_ok=True)
    begin = time.time()
    with log.open("w") as f:
        code = subprocess.run([sys.executable, *cmd], stdout=f, stderr=subprocess.STDOUT, cwd=ROOT).returncode
    last = log.read_text().strip().splitlines()[-1:] or [""]
    return f"{'ok  ' if code == 0 else 'FAIL'} {name} {time.time() - begin:.0f}s {last[0][:160] if code else ''}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bench", nargs="*")
    ap.add_argument("--platform", default="sky130hd")
    ap.add_argument("--set", default="sync", choices=(*VARIANTS, "sim", "lec"))
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--only", nargs="*", help="restrict to these variants")
    ap.add_argument("--corners", nargs="*", default=["typ"])
    a = ap.parse_args()
    base = ROOT / "build/desync" / a.platform
    jobs = []
    for b in a.bench or [n for n, b in benches().items() if not b.large]:
        if a.set == "lec":
            jobs += [(f"{b}/{r.parent.name}/lec", ["backend/desync/lec.py", str(r.parent), "--mutants", "5"],
                      r.parent / "lec.json", r.parent / "lec.log")
                     for r in sorted((base / b).glob("*/result.json")) if not r.parent.name.endswith(("_cts", "_synth"))]
            continue
        if a.set == "sim":
            for r in sorted((base / b).glob("*/result.json")):
                if r.parent.name.endswith(("_cts", "_synth")):
                    continue
                for c in a.corners:
                    jobs.append((f"{b}/{r.parent.name}/{c}", ["backend/desync/gatesim.py", str(r.parent), "--power", "--corner", c],
                                 r.parent / f"sim_{c}.json", r.parent / f"sim_{c}.log"))
            continue
        for tag, extra in VARIANTS[a.set]:
            if a.only and tag not in a.only:
                continue
            if b in ONE_SCC and not tag.startswith(("sync", "single", "level_direct")):
                continue
            jobs.append((f"{b}/{tag}", ["backend/desync/flow.py", b, "--platform", a.platform, "--threads", str(a.threads), *extra],
                         base / b / tag / "result.json", base / b / f"{tag}.log"))
    failed = 0
    with ThreadPoolExecutor(a.jobs) as pool:
        for f in as_completed([pool.submit(run, *j) for j in jobs]):
            failed += f.result().startswith("FAIL")
            print(time.strftime("%H:%M:%S"), f.result(), flush=True)
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
