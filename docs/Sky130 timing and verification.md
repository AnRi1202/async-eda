# Sky130 timing and verification

The workbench generates Verilog and compares behavioral output sequences for its five bundled designs. To test whether a physical implementation gives data enough time to settle, run the sky130hd backend. It places and routes a candidate circuit, measures the data and request paths using extracted parasitics, resizes the delay lines and repeats.

## Run the arithmetic example

These commands assume a Linux checkout, Docker access, Python 3.10+, Yosys and an extracted OSS CAD Suite. The ORFS image includes OpenROAD, OpenSTA and the sky130hd platform. Gate simulation additionally reads functional cell models and uses an Icarus build with `-ginterconnect` support. Set the paths below to the location of your suite.

```sh
export PATH="$HOME/tools/oss-cad-suite/bin:$PATH"
export SKY130_MODELS="$HOME/tools/oss-cad-suite/examples/eqy/spm"
export SKY130_IVERILOG_BIN="$HOME/tools/oss-cad-suite/bin"
docker pull openroad/orfs:26Q4-192-g0b5664359
python3 backend/sky130hd/generated_flow.py pipe3
```

Check that `$SKY130_MODELS` contains `sky130_fd_sc_hd.v` and `primitives.v`. This repository supplies the click and delay-line wrappers. Keep third-party PDK and cell models in their respective tool installations. To use a compatible alternative ORFS build, set `ORFS_IMAGE`. The pinned image is the reference for the reported experiments.

The flow prints the run directory under `build/sky130hd/pipe3/generated_*/`. Each numbered subdirectory is one routed iteration. It starts with one buffer per link, sizes the delay based on extracted paths, and checks the new route. The default required bundling margin is 20%. Use `--margin 0.25` to request 25% and `--max-routes` to bound the number of routing attempts. The same entry point accepts `fifo4`, `pipe4`, `gcd4`, `gcd_transaction` and the [EPFL int2float benchmark](Public%20benchmark%20verification.md).

For a reference run at TT, 25 °C and 1.80 V, `pipe3` started at a minimum bundling margin of −26.6%. The second route used six buffers on the first link and one on the second. Its minimum margin was +40.4%, with worst max/min slacks of +0.089/+0.126 ns. Each of the three final SDF simulations applied 311 interconnect delays and matched 67 output transactions. The workbench’s 12/4 buffer preset reproduces the behavioral reference example.

| File relative to the run directory | What it tells you |
| --- | --- |
| `iterations.tsv` | Buffer counts, data budgets, worst max/min slack and minimum bundling margin for each iteration. |
| `<iteration>/pipe3_async.sdc` | Local click clocks, maximum delays for data and minimum delays on request paths. |
| `<iteration>/post_route/bundling.tsv` | Data and request delays for each region pair, including rising and falling requests. |
| `<iteration>/post_route/sta_summary.tsv` | Worst max and min slack for the applied constraints. |
| `<iteration>/gatesim/sdf_annotation_7.log` | SDF annotation diagnostics for the first final comparison. The driver checks the applied interconnect count. |
| `<iteration>/gatesim/sync.log`, `gate.log` | The synchronous reference and routed output traces for comparison. Seed-specific gate logs are also retained. |

A successful run checks the configured margin, nonnegative constrained slacks, and output transactions for timing seeds 7, 11 and 23. For `pipe3` each comparison includes 64 input transactions plus three initial stage values. The SDF simulation checks the sequence with annotated propagation delays. STA checks setup and hold. The environment timing for input data, reset release, and on-chip variation needs separate treatment for a physical design.

## Feedback and corner results

The autonomous GCD uses forward and return delay lines. Its controller must also wait long enough for the next step-enable decision to settle. The optional `--corner-libs` argument accepts a directory of sky130hd NLDM Liberty files for this design. The experiment changes cell libraries while holding the routed geometry and extracted interconnect fixed.

The checked-in result tables accompany the GCD experiment report. The timing table distinguishes a single fixed budget applied across corners from a budget fitted and rechecked at each corner. The energy estimates combine simulated switching activity with the physical-design models.

- [GCD post-route validation and comparison](Autonomous%20GCD%20after%20routing.md)
- [GCD timing and functional results by PVT corner](results/GCD%20timing%20and%20functional%20results%20by%20PVT%20corner.tsv)
- [GCD transaction area, latency and energy](results/GCD%20transaction%20area%20latency%20and%20energy.tsv)
