# Desynchronising arbitrary RTL

[日本語](任意の同期RTLの非同期化.md) · [Documentation index](README.md)

`async_eda.convert` turns synchronous Verilog into a bundled-data asynchronous circuit for any register dependencies, including values that skip stages, reconvergence and loops. A separate program reads the emitted Verilog back and checks that its control is correct. The paper draft is [paper/main.tex](paper/main.tex); `docs/paper/build.sh` builds the PDF.

## Main results

- **The smallest groups of registers (regions) are the strongly connected components of the register graph.** Any finer split deadlocks unless storage is added.
- **The partition and the latency of one controller set a lower bound on the cycle time.** No arrangement of requests and acknowledges can beat the bound, and the plain request/acknowledge network practically reaches it. Optimising the control saves area, not time.
- **More regions make the circuit slower.** One region is fastest; a finer split makes fewer registers switch at once. The `timed` policy keeps as many regions as a given cycle time allows.

## How it works

![Three regions and their control](images/Regions%20and%20control%20network.svg)

Each region has a click controller whose pulse clocks all of its registers. If region `j` reads a value of region `i`, two connections are made.

| Signal | Meaning | Requirement |
| --- | --- | --- |
| Request `i → j` | The new value of `i` has passed the logic and reached `j` | Delay line ≥ data delay × (1 + 20 % margin) |
| Acknowledge `j → i` | `j` has captured the value, so `i` may move on | The value stays until the hold time of `j` is over |

If C also uses a value of A that skips B, C has to acknowledge A. Without this connection A could launch its next value before C has captured, and C would read one value too far ahead.

### Conditions for correctness

The control is a marked graph: clicks are its vertices, comparators its edges. Request edges start with one token, acknowledge edges with none. Under the following conditions each register captures at its k-th click the value that the synchronous circuit holds after cycle k (Theorem 1 of the paper).

| Condition | Content | Checked by |
| --- | --- | --- |
| C1 | No cycle without a token (no deadlock) | `certify.py` |
| C2 | No edge ever holds more than one token (no request is overtaken) | `certify.py` |
| C3 | Every dependency `i → j` has a path from `i` to `j` with at most one token and a path from `j` to `i` with none | `certify.py` |
| C4 | The registers of a region share one click and the common reset | `certify.py` |
| B1 | Minimum delay of the forward path in C3 ≥ data delay × (1 + margin) | `backend/desync/flow.py` (STA) |
| B2 | Minimum delay of the return path in C3 ≥ hold requirement | same |

B1 speaks of paths, so a dependency does not need its own request. If a path through another region is slow enough, its comparator and delay line can go. `minimize.py` uses this freedom to shrink the control.

## Example: three stages with a skipping value

In [examples/skip3/skip3.v](../examples/skip3/skip3.v) region B holds the sum of the two values of A, and C holds the value of B xor the product of the values of A. The product skips B.

Assume logic delays of 2.0 ns (A→B), 1.5 ns (B→C) and 3.0 ns (A→C), a margin of 20 % and a latency of a = 0.9 ns per controller. The requests then need 2.4, 1.8 and 3.6 ns.

![Partition and cycle time](images/Partition%20and%20cycle%20time.svg)

| Partition | Cycle that sets the period | Lower bound |
| --- | --- | ---: |
| A / B / C | request A→C 3.6 + acknowledge C→B 0.9 + acknowledge B→A 0.9 | 5.4 ns |
| A and B merged / C | request A→C 3.6 + acknowledge C→A 0.9 | 4.5 ns |
| all merged | request to itself 3.6 | 3.6 ns |

In the first row A may launch its next value only after B has captured, and B may move on only after C has captured. Two acknowledges therefore follow each other between a click of C and the next click of A. Every further stage that a value skips adds one more.

`merge_for_cycle` picks an acknowledge on the cycle that sets the period, merges the regions at its ends, and repeats this until the target is met.

To convert the example, write the delays above by region number and run the tool.

```sh
cd async-eda
echo '{"0,1": 2.0, "1,2": 1.5, "0,2": 3.0, "in,0": 0.3, "2,out": 0.3}' > build/skip3.json
PYTHONPATH=src python3 -m async_eda.convert skip3 examples/skip3/skip3.v \
  --policy level --delays build/skip3.json --out build/convert/skip3 --check
```

```text
skip3: 4 registers, 64 bits, 3 regions, 5 dependencies
control: 7 comparators, 35 delay units (direct: 10, 49); predicted cycle 4.86 ns
certificate: live, one-bounded, ordered
simulation: 4/4 environment timings give the 300 reference tokens
```

One request and acknowledge per dependency would take 10 comparators and 49 delay units; minimisation leaves 7 and 35. The predicted cycle differs from the table because the command assumes another default latency per controller. Measured delays replace it after placement.

## Choosing a partition

| `--policy` | Regions | Use it when |
| --- | --- | --- |
| `timed` (default) | As fine as the cycle of one region × (1 + `--slack`) allows | The switching peak should spread without losing much speed |
| `single` | All registers in one | Speed and area come first |
| `level` | One per pipeline depth | The pipeline has no skipping values |
| `scc` | Strongly connected components, the finest split | You want to see the limit |
| `greedy` | At most `--regions`, with few channels between them | You compare at a fixed number of regions |

## Layout and sign-off

```sh
/usr/bin/python3 backend/desync/flow.py uart --platform sky130hd --policy timed   # place, route, size the delay lines
/usr/bin/python3 backend/desync/lec.py build/desync/sky130hd/uart/timed_min       # formal equivalence with the reference
/usr/bin/python3 backend/desync/gatesim.py build/desync/sky130hd/uart/timed_min --power
```

`flow.py` sizes the delay lines on the parasitics after clock-tree synthesis, routes the design, and checks B1 and B2 again on extracted parasitics. Three effects need care.

- **Static timing analysis cuts the control loops where it likes.** The delay of a cut arc then vanishes from path reports and from the SDF file. `flow.py` splits every click gate into an exit and an entry, measures the delay of each comparator arc, and adds them up on its own graph.
- **The delay cells of gf180 are up to 37 % slower for falling than for rising edges.** A two-phase request alternates between both, so the slower one sets the period. The line is inverted halfway to balance them.
- **A phase register inside the click tree delays every acknowledge by the insertion delay of the tree.** The larger the region, the deeper its tree, and the delays add up along a chain of acknowledges. `click_node` therefore holds two click gates: one clocks the phase register only, the other is the root of the click tree. The time between the two gates is read from the SDF file and added to the required time of the data.

<!-- results -->
