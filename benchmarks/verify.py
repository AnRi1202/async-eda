"""Compare pinned public hardware with async-eda's generated RTL."""

import argparse
import csv
import hashlib
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from async_eda.flowcheck import read_trace, run_iverilog
from async_eda.netlist import synth_to_json
from async_eda.pipeline import generate_pipeline

CLICK = Path(__file__).resolve().parent / "async_click"
CLICK_REV = "4e3c80fec214222e2d2934e93969e34939116985"
EPFL_SHA256 = "0e150d1dba8628b42f44206f74a4d45138da50e7e4f4c384b4530ff5f1ec5151"
SEEDS = (7, 11, 23)
CELLS = sorted((ROOT / "cells").glob("*.v"))


def check_trace(label, actual, expected):
    if len(actual) != len(expected):
        raise ValueError(f"{label}: got {len(actual)} outputs, expected {len(expected)}")
    for index, (a, b) in enumerate(zip(actual, expected)):
        if a != b:
            raise ValueError(f"{label}: output {index} is {a}, expected {b}")


def result_row(circuit, seed, values):
    canonical = "".join(f"{value}\n" for value in values).encode("ascii")
    return circuit, seed, len(values), hashlib.sha256(canonical).hexdigest()


def compile_reference(checkout, directory):
    rev = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    if rev != CLICK_REV:
        raise ValueError(f"Async-Click-Library must be checked out at {CLICK_REV}")
    subprocess.run(["git", "-C", checkout, "diff", "--quiet", "HEAD", "--", "src"], check=True)
    sources = checkout / "src"
    # The upstream delay chain uses a locally declared LUT1 component and imports
    # its vendor declaration. Supply the package and the default work binding.
    args = ["ghdl", "-a", "--std=08", "-fsynopsys"]
    subprocess.run([*args, "--work=unisim", CLICK / "vcomponents.vhd"], cwd=directory, check=True)
    files = ["misc/defs.vhd", "components/delay_element.vhd", "components/decoup_hs.vhd",
             "components/barrier.vhd", "components/join.vhd", "components/reg_fork.vhd",
             "components/fork.vhd", "components/DEMUX.vhd", "components/MUX.vhd", "components/merge.vhd",
             "funcblocks/add_block.vhd", "funcblocks/a_minus_b.vhd", "funcblocks/b_minus_a.vhd",
             "funcblocks/sel_a_larger_b.vhd", "funcblocks/sel_a_not_b.vhd",
             "examples/fibonacci.vhd", "examples/GCD.vhd"]
    subprocess.run([*args, "-P.", CLICK / "lut1.vhd", *(sources / f for f in files),
                    CLICK / "reference_tb.vhd"], cwd=directory, check=True)


def run_click(checkout, work):
    compile_reference(checkout, work)
    sync_sources = [CLICK / "gcd8.v", ROOT / "examples/gcd_transaction/gcd_transaction.v", CLICK / "fib16.v"]
    generated = []
    for top in ("gcd8", "fib16"):
        netlist = synth_to_json(sync_sources, top, work / f"{top}.json", check=True, unmap_enable=True)
        rtl = work / f"{top}_async.v"
        generate_pipeline(netlist, top, rtl, [1, 12], enable_port="step_enable")
        generated.append(rtl)

    # GHDL and Icarus run in a separate directory for each stall schedule.
    with ThreadPoolExecutor(max_workers=len(SEEDS)) as pool:
        jobs = [pool.submit(run_click_seed, seed, work, sync_sources, generated) for seed in SEEDS]
        return [row for job in jobs for row in job.result()]


def run_click_seed(seed, work, sync_sources, generated):
    fib_values = [1, 1]
    while len(fib_values) < 128:
        fib_values.append((fib_values[-2] + fib_values[-1]) % 65536)
    rows = []
    run = work / f"seed-{seed}"
    run.mkdir()
    # Start with the authors' (210, 33). A stride of 1 modulo 255
    # permutes all 255^2 positive input pairs, in a different order per seed.
    indices = ((209*255 + 32 + i*(1 + 255*seed)) % 255**2 for i in range(255**2))
    pairs = [(index // 255 + 1, index % 255 + 1) for index in indices]
    expected = {"gcd": [math.gcd(a, b) for a, b in pairs], "fib": fib_values}
    (run / "operands.txt").write_text("".join(f"{256*a+b}\n" for a, b in pairs))
    subprocess.run(["ghdl", "--elab-run", "--std=08", "-fsynopsys", f"-P{work}",
                    f"--workdir={work}", "reference_tb", f"-gseed={seed}", "--assert-level=error"],
                   cwd=run, check=True)
    for name, sources in (("sync", sync_sources), ("async", [*generated, *CELLS])):
        exe = run / (name + ".vvp")
        flags = ["-DASYNC"] if name == "async" else []
        subprocess.run(["iverilog", "-g2012", "-s", "candidate_tb", f"-Pcandidate_tb.SEED={seed}",
                        *flags, "-o", exe, CLICK / "candidate_tb.v", *sources], check=True)
        subprocess.run(["vvp", "-n", exe], cwd=run, check=True)
        for key in expected:
            (run / f"candidate_{key}.txt").rename(run / f"{name}_{key}.txt")
    for key, oracle in expected.items():
        for variant in ("reference", "sync", "async"):
            trace = (run / f"{variant}_{key}.txt").read_text().splitlines()
            check_trace(f"{key} {variant} seed {seed}", list(map(int, trace)), oracle)
        rows.append(result_row(key, seed, oracle))
    return rows


def run_epfl(work):
    example = ROOT / "examples/epfl_int2float"
    original = example / "rtl/int2float.v"
    if hashlib.sha256(original.read_bytes()).hexdigest() != EPFL_SHA256:
        raise ValueError("EPFL netlist differs from the pinned upstream file")
    sources = [example / "epfl_int2float.v", original]
    top = "epfl_int2float"
    netlist = synth_to_json(sources, top, work / "epfl.json", check=True)
    rtl = work / f"{top}_async.v"
    generate_pipeline(netlist, top, rtl, [1])
    tb = example / f"tb_{top}.v"
    rows = []
    for seed in SEEDS:
        params = {"TSEED": seed, "N": 2048}
        sync = read_trace(run_iverilog([tb, *sources], work, f"sync_{seed}", top=tb.stem, params=params))["out"]
        actual = read_trace(run_iverilog([tb, rtl, *CELLS], work, f"async_{seed}", top=tb.stem,
                                         defines=["ASYNC"], params=params))["out"]
        if len(sync) != 2050 or any(set(v.lower()) & {"x", "z"} for v in sync):
            raise ValueError("invalid EPFL synchronous trace")
        check_trace(f"EPFL int2float seed {seed}", actual, sync)
        rows.append(result_row(top, seed, [int(v, 16) for v in actual]))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--click-source", required=True, type=Path, help="pinned Async-Click-Library checkout")
    args = parser.parse_args()
    base = ROOT / "build/public-benchmarks"
    base.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix="verification-", dir=base))
    print(work, flush=True)
    rows = run_click(args.click_source.resolve(), work) + run_epfl(work)
    with (work / "results.tsv").open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(("circuit", "timing_seed", "matched_outputs", "trace_sha256"))
        writer.writerows(rows)
    print((work / "results.tsv").read_text(), end="")


if __name__ == "__main__":
    main()
