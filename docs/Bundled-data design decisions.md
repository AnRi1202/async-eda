# Bundled-data design decisions

For a linear pipeline, async-eda keeps the original edge-triggered data registers and groups registers at the same transaction depth under one local click pulse. The two eight-bit input registers in `pipe3` share one pulse. The nine-bit sum has a separate pulse. This lets the original arithmetic remain in the datapath while the controller decides when each region can capture it. [Generated pipeline code](../src/async_eda/pipeline.py) · [Japanese design notes](束データ方式%20決定メモ.md)

## Handshake and storage

A two-phase channel represents a new event by toggling a wire. A source with an outstanding request holds its data until acknowledgement. A full generated linear pipeline starts with a reset token in every stage. Reset phases alternate from the output towards the input, the receiver starts with `out_ack=0`, and the sender aligns `in_req` with `in_ack`. A three-stage pipeline therefore delivers three initial outputs and one output for each new input. In the autonomous feedback mode, the source RTL defines the external protocol and initial tokens.

The controller choice follows the Click implementation style, which uses edge-triggered storage and two-phase handshakes. Edge is an earlier public RTL-to-bundled-data flow with latch conversion and commercial back ends. Yak accepts a dedicated language and generates bundled-data designs and timing constraints. The project’s engineering question is whether a group of Yosys registers can be transformed, constrained and delay-matched with an open physical flow. The research notes record the source passages in `peeters-2010-click-elements-abstract.md:9`, `zhang-2018-edge-open-source-rtl-to-bd-abstract.md:9`, `github-edge-rtl-to-bundled-data.md:134` and `arxiv-2308.04189-yak-bundled-data.txt:20–26,375–376` under `~/research/async-bundled-data-eda/sources/`. [Click](https://doi.org/10.1109/ASYNC.2010.11) · [Edge](https://github.com/nobodybutyou1/Edge) · [Yak](https://arxiv.org/abs/2308.04189)

## Matching the request delay to the data path

A buffer chain delays the forward request so that the destination sees stable data at its capture pulse. In the two-bank feedback case the newly committed state also feeds the next prepare operation, so the return path has its own delay line. The behavioral cell models let a testbench exercise the protocol. The physical flow instantiates sky130hd cells, then measures the routed circuit to choose the buffer counts. The default required margin is 20%.

| Implementation choice | How to inspect it |
| --- | --- |
| Define a local clock at each click gate output | Look for `create_clock` on `u_click_<index>.u_fire/X` and `set_propagated_clock` in the generated SDC. |
| Bound the data path and the request separately | Each region pair gets a clock-to-clock `set_max_delay` and a `set_min_delay` from the upstream phase register clock pin to the downstream firing gate input. Inspect minimum slack as well as maximum slack. |
| Preserve controller logic and delay cells | The pre-synthesis Tcl marks the required gates and delays. The phase flip-flops remain available for clock-tree insertion. |
| Measure bundling after routing | For each pair, take the smaller of the rising and falling request arrivals, add capture clock latency minus setup, divide by the maximum data arrival, then subtract one. |

A positive bundling margin describes the measured relative arrival times for a pair. Slack describes whether the chosen SDC budgets are met. The two values can differ. For example, the hand-written `pipe3` with buffers 4/2 had a positive measured margin and a negative minimum slack. [Constraint generator](../backend/sky130hd/constraints.py) · [Post-route measurement](../backend/sky130hd/post_route_sta.tcl) · [Development results](Development%20plan%20and%20results.md)

## What the checks establish

The RTL tests compare transaction values and ordering under varying receiver stalls. The physical flow also checks routed slacks, bundling margins, SDF interconnect annotation and complete output sequences. The local clocks provide timing reference points for STA. The environment still needs an input setup and reset-release contract. A request soon after reset release can arrive while internal phase registers are still in reset. Dedicated tests exercise restart at stated intervals. A general recovery/removal constraint and interfaces to arbitrary clock domains remain open work. [Timing and verification guide](Sky130%20timing%20and%20verification.md)
