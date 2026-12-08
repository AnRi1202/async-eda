# Public benchmark verification

Can the generated circuit produce the same transactions as an independently written asynchronous implementation? For GCD and Fibonacci, the comparison runs the published VHDL itself in GHDL, the synchronous specification in Icarus Verilog, and the Verilog produced by async-eda in Icarus. For EPFL `int2float`, the converter takes the published combinational logic inside a two-stage register wrapper. That circuit was also routed and checked with extracted delays. [日本語の検証結果](公開ベンチマークの検証.md)

| Circuit | External reference | Coverage for each of three timing seeds |
| --- | --- | --- |
| Eight-bit GCD | Async-Click-Library's phase-decoupled GCD | All 65,025 ordered pairs of positive eight-bit operands. Each pair produces one result. |
| Sixteen-bit Fibonacci | Async-Click-Library's Fibonacci generator | First 128 output tokens, including the initial 1 and repeated 16-bit overflow. |
| EPFL `int2float` | Bit-for-bit copy of EPFL's Verilog netlist | All 2,048 eleven-bit inputs, plus two initial pipeline outputs. Both behavioral and routed runs compare 2,050 outputs. |

## Comparing independent asynchronous implementations

The GCD and Fibonacci reference circuits come from the public implementation accompanying Mardari, Jelčicová and Sparsø’s ASYNC 2019 paper. The reference code is BSD-2-Clause and pinned to commit `4e3c80fec214222e2d2934e93969e34939116985`. GHDL compiles the upstream top levels, controllers, function blocks, register initialization and delay-chain architecture directly from the checkout. For the chain’s Xilinx LUT1 with `INIT="10"`, the harness provides an identity simulation model. Timing inside the upstream VHDL, including the delay per chain stage, is retained. Sources recorded with the research notes include `mardari-2019-two-phase-fpga-abstract.md:5–9`. [Upstream code and license](https://github.com/zuzkajelcicova/Async-Click-Library/tree/4e3c80fec214222e2d2934e93969e34939116985) · [Paper](https://doi.org/10.1109/ASYNC.2019.00010)

**GCD.** The upstream design accepts a word containing two eight-bit operands and returns the converged value in both bytes. The harness checks that both bytes agree. On the converter side, it elaborates the project's synchronous GCD at eight bits and generates autonomous prepare/commit control using `step_enable`. The first pair is (210, 33), the input used by the authors’ GCD bench. It must return 3. Each subsequent input comes from a permutation covering every ordered pair in 1…255, including equal operands and (255, 1). A zero operand paired with a nonzero operand does not converge in the upstream subtract-only loop, so the shared test domain starts at 1. The separate four-bit project regression covers zero handling.

**Fibonacci.** The native circuit releases an initial token holding 1. The comparison starts at that token and uses the recurrence 1, 1, 2, 3, 5, … modulo 65,536. It includes the transition from 46,368 to 9,489 at the first wrap. The synchronous specification uses two 16-bit registers and a phase bit. It is converted through the same autonomous generator as GCD.

For seeds 7, 11 and 23, the drivers vary the time between observing each output and acknowledging it. They sample the value and phase again immediately before acknowledgement and fail on a changed pending value or an unknown output. Each GCD input waits for acceptance. The harness checks the exact length and every output of all three implementations against Python's `math.gcd` or the modulo Fibonacci recurrence. A watchdog turns missing progress into a failure. This is a transaction-level comparison at the ports. The upstream and generated designs have different internal controllers and delay models, so the simulator timestamps do not give a speed comparison. [Comparison runner](../benchmarks/verify.py) · [VHDL and Verilog harnesses](../benchmarks/async_click) · [Results by timing seed](results/Public%20benchmark%20transaction%20checks.tsv)

## Converting an external datapath and closing timing

EPFL distributes `int2float` as a combinational logic synthesis benchmark under the MIT license. The original file is pinned to commit `82d8cc6910419298e713a46644ed59fd3df53038`. The runner verifies its SHA-256 before synthesis. The local wrapper registers the eleven input bits and the seven output bits, packed as `{E[2:0], M[3:0]}`. Each seed permutes the entire input space. The synchronous wrapper with the original netlist supplies the expected output sequence. The generated design uses two click regions. [EPFL benchmark suite](https://www.epfl.ch/labs/lsi/page-102566-en-html/benchmarks/) · [Pinned original](https://github.com/lsils/benchmarks/blob/82d8cc6910419298e713a46644ed59fd3df53038/random_control/int2float.v) · [Wrapper and license](../examples/epfl_int2float)

| sky130hd route at TT, 25 °C, 1.80 V | Delay buffers | Worst max / min slack (ns) | Minimum bundling margin |
| --- | ---: | ---: | ---: |
| Initial route with provisional budgets | 1 | +7.903 / −10.943 | −46.58% |
| Final route with measured budgets | 8 | +0.394 / +0.142 | +49.62% |

OpenSTA measured the final maximum data arrival at 1.967 ns. The minimum request arrivals were 2.877 ns on a rising transition and 2.782 ns on a falling transition. With the capture-clock/setup correction of 0.161 ns, the smaller request margin was 49.62%. Each of the three final SDF simulations applied all 512 interconnect delays and matched all 2,050 outputs. These are extracted single-corner results for the registered EPFL circuit. The external VHDL comparisons above use behavioral simulation. [Routing iterations](results/EPFL%20int2float%20routing%20iterations.tsv) · [Final path measurements](results/EPFL%20int2float%20post-route%20paths.tsv)

## Reproduce the checks

Use Python 3.10+, Git, Yosys, Icarus Verilog (`iverilog` and `vvp`) and GHDL with VHDL-2008 and Synopsys package support. The local RTL runs used Yosys 0.68, Icarus 12.0 and GHDL 5.0.0-dev. The SDF run used Icarus 13.0-devel with interconnect support. Run the following from the async-eda repository root.

```sh
git clone https://github.com/zuzkajelcicova/Async-Click-Library.git build/public-benchmarks/Async-Click-Library
git -C build/public-benchmarks/Async-Click-Library checkout --detach 4e3c80fec214222e2d2934e93969e34939116985
python3 benchmarks/verify.py --click-source build/public-benchmarks/Async-Click-Library
```

The result table includes a SHA-256 digest of each ordered output stream. The digest input uses one unsigned decimal value per line with an LF terminator. For the recorded EPFL run, the routed and behavioral streams also have identical digests.

The runner prints its new `build/public-benchmarks/verification-*/` directory. Each seed retains the GCD input order and the reference, synchronous and generated output traces. `results.tsv` is written after all comparisons pass. CI repeats the RTL checks on pinned sources. For a new physical run, follow the [sky130hd tool setup](Sky130%20timing%20and%20verification.md) and run the command below. The run directory contains iteration-by-iteration SDC, extracted path measurements, slack reports, SDF annotation logs and output traces.

```sh
python3 backend/sky130hd/generated_flow.py epfl_int2float
```
