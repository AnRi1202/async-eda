# Circuit workbench guide

[All documentation](README.md) · [日本語入門](はじめての非同期回路変換.md) · [Public benchmark results](Public%20benchmark%20verification.md)

The [public workbench](https://anri1202.github.io/async-eda/) opens a ready-to-inspect conversion. Every published example is generated from this repository’s RTL and simulated during the gallery build. A design can be shared with its own URL, such as the [autonomous GCD](https://anri1202.github.io/async-eda/#gcd_transaction).

## Read a region map

1. Open **Arithmetic pipeline**. The synchronous design captures `a` and `b` into `s1_a` and `s1_b` on the rising edge of `clk`.
2. Select **Region 2**. The register table shows a nine-bit `s2`. For inputs 3 and 5, this stage stores 8. The final stage computes `s2[8:1] ^ s2[7:0]`, which gives 12.
3. Select **Generated Verilog** and find `click_1`. The second controller drives the clock for `s2`. The map numbers regions from 1, and the Verilog numbers click wires from 0.
4. Open **Simulation**. The testbench feeds both implementations the same input sequence. Each row pairs values at the same output index, so the synchronous clock edge and the asynchronous output event can occur at different times. The pipeline examples include initial register contents before the first computed output. The displayed hexadecimal values come from the testbench stimulus.

A solid arrow shows the forward request between neighboring controllers. Its label is the number of delay buffers. The return delay in a feedback design qualifies the next prepare operation after commit. The register table shows data dependencies, including external inputs with the prefix `in:`. Aliases may appear under a port name after Yosys optimization. Use the generated Verilog for the complete wiring, including acknowledge paths.

## Run the local converter

Install Python 3.10 or later and put the OSS CAD Suite `bin` directory on your PATH. For example, if you extracted the suite under `$HOME/tools`, use the following commands in a POSIX shell. [OSS CAD Suite installation instructions](https://github.com/YosysHQ/oss-cad-suite-build#installation)

```sh
export PATH="$HOME/tools/oss-cad-suite/bin:$PATH"
python3 --version
yosys -V
iverilog -V
vvp -V
git clone https://github.com/AnRi1202/async-eda.git
cd async-eda
python3 workbench/app.py
```

After the five example simulations complete, the terminal prints a URL beginning with `http://127.0.0.1:`. Open that exact address. The default chooses a free port. Pass `--port 8765` for a fixed port and stop the server with Ctrl+C.

Select **Convert your RTL** and choose one self-contained source file up to 256 KiB. The file name prefills **Top module**. Edit it if the module has a different name. To try the whole workflow, choose [pipe3.v](../examples/pipe3/pipe3.v), leave the top as `pipe3`, choose **Linear pipeline**, and enter `12 4` for the delays. Look for regions with two, one and one registers. The **Generated Verilog** tab downloads the module. Link it with the cells in [cells/](../cells) for behavioral simulation.

| Mode | Use it when | Delay entries |
| --- | --- | --- |
| Linear pipeline | Each path to a register crosses the same number of preceding stages. Output bits come directly from the last stage. | One count per inter-region link, in input-to-output order. |
| Stepped feedback | One external request represents one transition of the original register bank. Outputs expose registered state. | Forward, then return. |
| Autonomous feedback | The RTL owns the external transaction protocol and exposes a scalar output such as `step_enable` to identify useful internal transitions. | Forward, then return. Also enter the enable port name. |

Leaving the delay field blank inserts one buffer per link. Counts are integers, with zero permitted. Timing closure depends on cell delays and routing. Use the [physical flow](Sky130%20timing%20and%20verification.md) before interpreting a buffer count as sufficient for a technology.

Conversion uses local Yosys on the file you choose. Use your own trusted RTL. The server binds to the loopback interface and accepts conversions from its own page. Temporary synthesis files are removed after the response. Download the generated module before refreshing or replacing the custom design. Custom conversions show the region map and Verilog. The Simulation tab in bundled examples uses their design-specific testbenches.

## Command-line equivalents

Run these from the repository root. Only Yosys and Python are required for conversion. The first command reports register dependencies without generating an asynchronous module.

```sh
export PYTHONPATH=src
python3 -m async_eda pipe3 examples/pipe3/pipe3.v --out build/pipe3.json
python3 -m async_eda pipe3 examples/pipe3/pipe3.v --out build/pipe3.json \
  --async-verilog build/pipe3_async.v --delays 12 4
python3 -m async_eda gcd4 examples/gcd4/gcd4.v --out build/gcd4.json \
  --async-verilog build/gcd4_async.v --feedback --delays 1 10
python3 -m async_eda gcd_transaction examples/gcd_transaction/gcd_transaction.v \
  --out build/gcd_transaction.json --async-verilog build/gcd_transaction_async.v \
  --step-enable step_enable --delays 1 12
```

To build a read-only copy of the public UI for offline use, run `python3 workbench/app.py --export` and then `python3 -m http.server --bind 127.0.0.1 --directory build/workbench/site 8080`. Open `http://127.0.0.1:8080/`. This serves the generated example data and UI from disk.

## Common diagnostics

| Message or symptom | What to check |
| --- | --- |
| Missing tools | Start the workbench in the shell where all three EDA executables are on PATH. |
| Module not found | Enter the module declaration’s name. Combine dependent modules in one self-contained browser input or pass all source paths on the CLI. |
| Expected posedge clk and negedge rst_n | Use scalar ports named `clk` and `rst_n` with that edge and reset polarity on every converted register. |
| Missing or unbalanced data dependencies | Check for a bypass that brings data from two different transaction depths into one register. |
| Feedback or clock/reset used as data | For state feedback, select the matching feedback mode. Check the data logic for clock/reset signals. |
| Could not prove state holds | Ensure every state bit retains its value whenever the selected step-enable output is low. |
| Trace or timing question | Run the design’s testbench for behavior. Read the routed timing reports for the physical margin and timing assumptions. |
