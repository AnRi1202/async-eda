# Autonomous GCD after routing

One input request starts one calculation. With operands (15, 6), the four-bit subtractive GCD moves through (9, 6), (3, 6) and (3, 3), then publishes 3. The sender holds the operands until `in_ack` acknowledges the input. The circuit holds the result and the `out_req` phase until the receiver returns `out_ack`. A pending result can stall the next input. [Input RTL](../examples/gcd_transaction/gcd_transaction.v) · [Japanese report](自律GCDの配線後検証と同期回路との比較.md)

## How the circuit makes progress

The synchronous reference asserts `step_enable` while it is computing or can accept a new request. The converter asks Yosys SAT whether any register could change with reset inactive and `step_enable=0`, for arbitrary current state and inputs. A successful proof permits a skipped idle transition. A prepare pulse captures the next state in shadow registers. A commit pulse copies the shadow registers into architectural state. The delayed return signal must arrive after both the next-state data and the next prepare-enable decision have settled. The external sender must keep a pending request and its data stable.

## Functional and timing checks

The recorded experiment covered all 256 four-bit operand pairs, including zero and equal operands. Each output was checked against the modulo-based Euclidean algorithm and the synchronous RTL. Three input orders exercised different sender and receiver timing. The receiver stalled every seventh result for 80 ns. The checker required exactly 256 accepted inputs and 256 results, plus an empty interface at the end. A separate test reset the circuit during subtraction and while a result was pending. With reset held for 20 ns and a 10 ns recovery interval, the restarted circuit returned 7 for (0, 7).

The design was routed in sky130hd at TT, 25 °C, 1.80 V. With one buffer each way, the return margin was −54.3% and the first SDF result for (0, 7) was wrong. Eleven return buffers passed at TT but left 17.7% at SS, −40 °C, 1.28 V. The third route used one forward and twelve return buffers. Each of 16 Liberty corners met the 20% target and returned 256 correct results. The TT simulation annotated all 380 interconnects. [Per-corner timing and functional results](results/GCD%20timing%20and%20functional%20results%20by%20PVT%20corner.tsv)

| Quantity on the final route | Worst across 16 corners | Cell condition |
| --- | ---: | --- |
| Forward bundling margin | 56.3% | SS, −40 °C, 1.28 V |
| Return bundling margin | 31.9% | SS, −40 °C, 1.28 V |
| Time from enable settling to return arrival | 1.537 ns | FF, −40 °C, 1.95 V |
| Max / min slack with a corner-specific SDC | +0.125 / +0.150 ns | FF, −40 °C, 1.95 V |

The corner audit holds the routed geometry and extracted wire parasitics fixed and changes the cell library. Applying the TT budget to all corners gave worst max/min slacks of −15.089/−0.697 ns. The positive slacks in the table use budgets recomputed and checked at each corner. Wire RC corners, within-die variation, external hazards and silicon measurements are outside this experiment.

## Synchronous comparison

Both synchronous baselines used a 2.5 ns clock. Latency is measured from the input acknowledgement to the output request. Area is routed standard-cell area. Energy is an estimate from SDF switching traces, Liberty and SPEF. Each VCD was mapped back to physical pin names and checked for full annotation. Total power multiplied by the observation interval, including reset and idle time, was divided by 256 delivered results. Entries below are TT averages over three input orders. [Per-run area, latency and energy](results/GCD%20transaction%20area%20latency%20and%20energy.tsv)

| Implementation | Area (µm²) | Mean latency (ns) | Continuous input (pJ/result) | 250 ns between inputs (pJ/result) |
| --- | ---: | ---: | ---: | ---: |
| Synchronous, register enable | 1,413.86 | 13.63 | 23.37 | 119.49 |
| Synchronous, integrated clock gate | 1,353.80 | 13.58 | 12.62 | 14.97 |
| Autonomous asynchronous | 2,102.02 | 27.57 | 26.84 | 26.94 |

With sparse inputs the ungated clock rose 25,652 times. The gated clock rose 1,648 times, as did each asynchronous stage clock. The integrated-clock-gate design had the lowest area, latency and estimated energy in this comparison. Input setup differed with the interface. Synchronous inputs arrived 0.1 ns after an edge. The asynchronous sender placed data 4–8 ns before toggling the request.

## Reproduce the experiment

Follow the [sky130hd tool setup](Sky130%20timing%20and%20verification.md), then run the following in the project root. `SKY130HD_LIB_DIR` is the directory of corner Liberty files for the HD library. The recorded audit used sky130A revision `8afc8346a57fe1ab7934ba5a6056ea8b43078e71`. Set `FINAL_ROUTE` to the numbered iteration printed by the successful SDF run.

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 backend/sky130hd/generated_flow.py gcd_transaction --corner-libs "$SKY130HD_LIB_DIR"
python3 backend/sky130hd/compare_gcd.py "$FINAL_ROUTE"
```

The [public benchmark comparison](Public%20benchmark%20verification.md) exercises the eight-bit version against an independent asynchronous GCD. Its results concern transaction behavior. The PVT and energy figures above belong to the four-bit design.
