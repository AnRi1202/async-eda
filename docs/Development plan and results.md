# Development plan and results

The target is a reproducible path from synchronous Verilog to an asynchronous bundled-data circuit, its timing constraints and post-route evidence. OpenROAD/OpenSTA on sky130hd is the implemented physical back end. Reusing the constraints with Innovus is a planned comparison. [Japanese development log](非同期EDAツール%20開発計画書.md) · [Design decisions](Bundled-data%20design%20decisions.md)

| Stage | Implemented and exercised | Remaining scope |
| --- | --- | --- |
| Partitioning | Yosys flattens the design and preserves word-level operators. The generator groups registers by input depth and checks common clock/reset conventions. | Arbitrary unbalanced reconvergent paths and memories. |
| Control insertion | Two-phase click controllers for linear pipelines, and prepare/commit banks for stepped or autonomous feedback. | General fork/join control-network synthesis. |
| Constraints and sizing | Generated local clocks and max/min path budgets, followed by iterative delay sizing on extracted routes. | Broader technology coverage and comparison with Innovus. |
| Verification and evaluation | Structural comparison with hand-written pipelines, transaction scoreboards, feedback protocol checks, SDF runs and GCD PVT/power studies. | General reset recovery/removal and external I/O constraints. |

## Hand-written references and generated pipelines

The project started with a four-stage shift register and a three-stage arithmetic pipeline. Their hand-written asynchronous RTL and SDC established where the click clocks and path endpoints should be placed. Shortening the hand-written arithmetic pipeline to zero buffers on its first link produced a −42% margin and the first wrong output at index 5 in SDF simulation. Structural regression now checks the types, parameters and bit-level connectivity of regenerated versions. [Pipeline regression](../tests/test_pipeline.py)

The automated flow starts with one buffer per link and a provisional 10 ns budget, routes the circuit and measures each pair. It derives a budget from the measured data delay, includes a route-change allowance, then increases the request buffers where needed. It re-routes and checks the resulting circuit. These historical examples each closed on the second route at TT, 25 °C, 1.80 V. Reported outputs include initial stage values.

| Generated circuit | Final buffers | Worst max / min slack (ns) | Minimum bundling margin | Matching SDF outputs per seed |
| --- | --- | --- | ---: | ---: |
| Four-stage FIFO | 1, 1, 1 | +0.123 / +0.337 | 95.5% | 68 |
| Three-stage arithmetic pipeline | 6, 1 | +0.089 / +0.126 | 40.4% | 67 |
| Four-stage arithmetic pipeline | 7, 1, 3 | +0.092 / +0.108 | 36.1% | 68 |

## Feedback and independent references

In stepped GCD, one request advances the state machine by one synchronous step. A shadow bank prepares the next state and a second bank commits it. Starting with one buffer in each direction left the return margin at −51.6% and produced a wrong intermediate state. With 1/10 buffers the measured return margin reached +39.6%. Each final SDF run reproduced 1,650 states, including two initial states. A separate finite-state handshake model checks progress and ordering for a one-bit datapath. [Feedback regression](../tests/test_feedback.py)

Autonomous feedback uses an explicit `step_enable` output and verifies that every register holds when it is low. In the autonomous GCD, one input pair starts the entire Euclidean computation. The four-bit physical experiment compares two synchronous baselines and 16 cell-library corners. External benchmarks exercise the numerical behavior of an eight-bit GCD and a Fibonacci generator against separately authored asynchronous implementations, and exercise a registered EPFL datapath through routing. [GCD results](Autonomous%20GCD%20after%20routing.md) · [Public benchmark verification](Public%20benchmark%20verification.md)
